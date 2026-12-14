/* Mimic Studio: real calls against the Mimic service API. No example data, no simulated states. */
"use strict";

const $ = (id) => document.getElementById(id);

const MAX_RECORD_S = 29.5;        // the server refuses clips over 30 s
const CHECK_INTERVAL_MS = 3000;   // api/check cadence while recording
const MIN_VOICE_S = 5;            // a voice clip must be at least 5 s

/* ---- Server identity (headers on every call) ---- */

let token = "";                   // X-Internal-Token; memory only, never stored
let identityVersion = 0;

function authHeaders() {
  const name = $("username").value.trim();
  const headers = name ? { "X-Requester-Username": name } : {};
  if (token) headers["X-Internal-Token"] = token;
  return headers;
}

/* ---- Errors and status ---- */

function showError(message) {
  const box = $("global-error");
  box.textContent = message;      // textContent only: server text is never HTML
  box.hidden = false;
}
function clearError() {
  const box = $("global-error");
  box.textContent = "";
  box.hidden = true;
}
/** One status line per concern; kind is "", "ok" or "bad". Only for elements with the .result class. */
function setStatus(id, text, kind = "") {
  const el = $(id);
  el.textContent = text;
  el.className = "result" + (kind ? " " + kind : " muted");
}

/** Parse any reply into {ok, status, data, message}. Non-JSON replies (proxies, HTML error pages) handled too. */
async function readReply(response) {
  let data = null;
  const raw = await response.text();
  try { data = raw ? JSON.parse(raw) : null; } catch { data = null; }
  if (data === null || typeof data !== "object" || Array.isArray(data)) {
    return {
      ok: response.ok,
      status: response.status,
      data: null,
      message: response.ok ? "" : `Request failed (${response.status}). The service reply was not readable.`,
    };
  }
  const message = typeof data.message === "string" && data.message
    ? data.message
    : (response.ok ? "" : `Request failed (${response.status}).`);
  return { ok: response.ok, status: response.status, data, message };
}

/** Fetch JSON with the auth headers; raises Error(message) on failure, AbortError passes through. */
async function api(path, { method = "GET", body, timeoutMs = 120000, signal } = {}) {
  if (!$("username").value.trim() && !path.startsWith("api/script")) throw new Error("Enter a username first.");
  const signals = [];
  if (signal) signals.push(signal);
  if (timeoutMs > 0) signals.push(AbortSignal.timeout(timeoutMs));
  const options = {
    method,
    headers: { ...authHeaders(), ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    cache: "no-store",
    redirect: "error",
  };
  if (signals.length === 1) options.signal = signals[0];
  else if (signals.length > 1) options.signal = AbortSignal.any(signals);
  if (body !== undefined) options.body = JSON.stringify(body);
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    if (error.name === "AbortError") throw error;
    if (error.name === "TimeoutError") throw new Error("The service took too long to reply. Try again.");
    throw new Error("Could not reach the Mimic service. Check the address and try again.");
  }
  const reply = await readReply(response);
  if (!reply.ok) throw new Error(reply.message);
  if (!reply.data) throw new Error("The service reply was not readable.");
  return reply.data;
}

/** Fetch binary (the MP3) with the auth headers; returns a Blob. */
async function fetchFile(path, signal) {
  let response;
  try {
    response = await fetch(path, {
      headers: authHeaders(), cache: "no-store", redirect: "error",
      signal: AbortSignal.any([signal, AbortSignal.timeout(60000)]),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    if (error.name === "TimeoutError") throw new Error("The audio took too long to load. Try again.");
    throw new Error("Could not load the audio file.");
  }
  if (!response.ok) {
    const reply = await readReply(response);
    throw new Error(reply.message);
  }
  return response.blob();
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result);
      resolve(result.slice(result.indexOf(",") + 1));   // base64 without a data: prefix
    };
    reader.onerror = () => reject(new Error("The recording could not be read."));
    reader.readAsDataURL(blob);
  });
}

function formatSeconds(seconds) {
  return Number.isFinite(seconds) ? seconds.toFixed(1) + " s" : "";
}

function stopClock(clock, seconds) {
  clock.textContent = seconds.toFixed(1) + " s";
  clock.dataset.live = "false";
}

/* ---- Tabs (tab semantics, arrow keys) ---- */

const tabs = [...document.querySelectorAll(".tab-button")];
function selectTab(button) {
  const panelId = button.getAttribute("aria-controls");
  stopOtherRecordings(panelId);
  for (const tab of tabs) {
    const current = tab === button;
    tab.setAttribute("aria-selected", String(current));
    tab.tabIndex = current ? 0 : -1;
  }
  for (const panel of document.querySelectorAll(".panel")) {
    panel.hidden = panel.id !== panelId;
  }
  if (panelId === "imitate-panel" && !imitScriptLoaded) {
    imitScriptLoaded = true;
    loadScript("imit-");
  }
}
for (const tab of tabs) {
  tab.addEventListener("click", () => selectTab(tab));
  tab.addEventListener("keydown", (event) => {
    let index = tabs.indexOf(tab);
    switch (event.key) {
      case "ArrowRight": index = (index + 1) % tabs.length; break;
      case "ArrowLeft": index = (index + tabs.length - 1) % tabs.length; break;
      case "Home": index = 0; break;
      case "End": index = tabs.length - 1; break;
      default: return;
    }
    event.preventDefault();
    const next = tabs[index];
    selectTab(next);
    next.focus();
  });
}

/* ---- Recording engine (shared by Create and Imitation) ----
 * MediaRecorder with a 1 s timeslice; auto-stop at 29.5 s. */

class Recorder {
  constructor(ui) {
    this.ui = ui;                 // {btn, stop, clock, onTick(seconds), onStopped(seconds)}
    this.stream = null;
    this.recorder = null;
    this.chunks = [];
    this.timer = null;
    this.startedAt = 0;
    this.seconds = 0;
    this.stopping = false;
    this.pending = false;
    this.version = 0;
    this.trackEnded = () => this.requestStop();
  }

  async start() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      throw new Error("This browser gives no microphone here (the page is not on a secure address, or it is framed without permission). Upload a file or type instead.");
    }
    const version = ++this.version;
    this.pending = true;
    try {
      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch {
        throw new Error("Microphone access failed. Allow access in the browser, upload a file, or type instead.");
      }
      if (version !== this.version) {
        stream.getTracks().forEach((track) => track.stop());
        return false;
      }
      this.stream = stream;
      for (const track of stream.getAudioTracks()) track.addEventListener("ended", this.trackEnded);
      const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported(t));
      const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      this.recorder = recorder;
      this.chunks = [];
      this.seconds = 0;
      this.stopping = false;
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) this.chunks.push(event.data);
      };
      recorder.onstop = () => {
        const seconds = this.stopping ? this.seconds : this.elapsedSeconds();
        this.clearTimer();
        this.releaseStream();
        this.recorder = null;
        this.ui.onStopped(seconds);
      };
      recorder.onerror = () => {
        this.abort();
        this.ui.onError();
      };
      this.startedAt = performance.now();
      recorder.start(1000);
      this.timer = setInterval(() => {
        const seconds = this.elapsedSeconds();
        this.ui.onTick(seconds);
        if (seconds >= MAX_RECORD_S) this.requestStop();
      }, 200);
      this.pending = false;
      return true;
    } catch (error) {
      if (version !== this.version) return false;
      this.abort();
      throw error;
    }
  }

  elapsedSeconds() {
    return (performance.now() - this.startedAt) / 1000;
  }

  /** Ask for a stop; idempotent, and a finished recording stays finished. */
  requestStop() {
    if (this.stopping || !this.recorder || this.recorder.state === "inactive") return;
    this.stopping = true;
    this.seconds = this.elapsedSeconds();
    this.clearTimer();
    this.recorder.stop();
    this.releaseStream();
  }

  clearTimer() {
    this.pending = false;
    clearInterval(this.timer);
    this.timer = null;
  }

  releaseStream() {
    if (!this.stream) return;
    for (const track of this.stream.getAudioTracks()) {
      track.removeEventListener("ended", this.trackEnded);
      track.stop();
    }
    this.stream = null;
  }

  /** Drop a recording where it stands: stop the microphone, keep nothing. */
  abort() {
    this.version++;
    this.clearTimer();
    if (this.recorder) {
      this.recorder.onstop = null;
      this.recorder.ondataavailable = null;
      this.recorder.onerror = null;
      if (this.recorder.state !== "inactive") this.recorder.stop();
    }
    this.recorder = null;
    this.chunks = [];
    this.releaseStream();
  }
}

/* ---- Create Impersonator: script + recording + reading check ---- */

let scriptText = "";
let imitScriptText = "";
let imitScriptLoaded = false;
let recordingActive = false;     // create-panel recording in progress
let readingDone = false;
let checkTimer = null;
let checkQueued = false;
let checkChain = Promise.resolve();   // serializes api/check: never two at once
let recordedSeconds = 0;
let previewUrl = null;
let lastCheckToken = 0;          // bumped at every start/stop; replies from an older recording are dropped
let captureMode = "record";
let uploadVersion = 0;
let saving = false;
const transcripts = { record: "", upload: "" };

const createRecorder = new Recorder({
  onTick: (seconds) => {
    $("record-clock").textContent = seconds.toFixed(1) + " s";
    $("record-clock").dataset.live = "true";
  },
  onStopped: onCreateRecordingStopped,
  onError: () => {
    finishCreateCapture();
    setStatus("heard-text", "Recording failed. Try again or upload a file.", "bad");
  },
});

const imitationRecorder = new Recorder({
  onTick: (seconds) => {
    $("imit-record-clock").textContent = seconds.toFixed(1) + " s";
    $("imit-record-clock").dataset.live = "true";
  },
  onStopped: onImitRecordingStopped,
  onError: () => {
    setImitRecording(false);
    stopClock($("imit-record-clock"), 0);
    setStatus("imit-record-status", "Recording failed. Try again or type the words.", "bad");
  },
});

function setCreateRecording(on) {
  const moveFocus = document.activeElement === $(on ? "record-btn" : "stop-btn");
  $("record-btn").hidden = on;
  $("record-btn").disabled = saving || !scriptText;
  $("record-btn").setAttribute("aria-disabled", String(createRecorder.pending));
  $("stop-btn").hidden = !on;
  $("new-script").disabled = on || createRecorder.pending;
  $("save-btn").disabled = on || saving || createRecorder.pending;
  if (moveFocus) $(on ? "stop-btn" : "record-btn").focus();
}

async function startCreateRecording() {
  if (createRecorder.pending) return;
  clearError();
  setStatus("save-status", "");
  resetRecording();
  $("record-btn").setAttribute("aria-disabled", "true");
  $("new-script").disabled = $("save-btn").disabled = true;
  setStatus("heard-text", "Waiting for microphone access…");
  try {
    if (!await createRecorder.start()) return;
  } catch (error) {
    setCreateRecording(false);
    setStatus("heard-text", error.message, "bad");
    return;
  }
  recordingScript = scriptText;
  $("transcript").value = recordingScript;
  recordingActive = true;
  readingDone = false;
  checkQueued = false;
  lastCheckToken++;
  setCreateRecording(true);
  $("check-progress").value = 0;
  $("progress-value").textContent = "0%";
  $("progress-text").textContent = "Listening for the script…";
  setStatus("heard-text", "");
  checkTimer = setInterval(enqueuePeriodicCheck, CHECK_INTERVAL_MS);
}

function stopCreateRecording() {
  createRecorder.requestStop();
}

function finishCreateCapture() {
  recordingActive = false;
  clearInterval(checkTimer);
  checkTimer = null;
  checkQueued = false;
  lastCheckToken++;   // replies for checks sent before this are dropped
  setCreateRecording(false);
  stopClock($("record-clock"), 0);
}

function onCreateRecordingStopped(seconds) {
  finishCreateCapture();
  stopClock($("record-clock"), seconds);
  recordedSeconds = seconds;

  const chunks = createRecorder.chunks;
  if (!chunks.length) {
    setStatus("heard-text", "Nothing was recorded. Try again.", "bad");
    return;
  }
  setRecordedAudio(new Blob(chunks, { type: chunks[0]?.type || "audio/webm" }));

  if (seconds < MIN_VOICE_S) {
    setStatus("heard-text",
      `Recorded ${seconds.toFixed(1)} s. Start over and record at least ${MIN_VOICE_S} s.`, "bad");
    return;
  }
  // One final check with the complete recording when the reading is not finished yet.
  if (!readingDone && scriptText === recordingScript) enqueueFinalCheck(lastCheckToken);
}

/* ---- api/check: every 3 s while recording, serialized, late replies ignored ---- */

function enqueuePeriodicCheck() {
  if (!recordingActive || checkQueued) return;
  checkQueued = true;
  const tokenAtEnqueue = lastCheckToken;
  const run = checkChain
    .then(() => runCheck("periodic", tokenAtEnqueue), () => runCheck("periodic", tokenAtEnqueue));
  run.then(clearQueued, clearQueued);
  function clearQueued() {
    if (tokenAtEnqueue === lastCheckToken) checkQueued = false;
  }
  checkChain = run.then(() => {}, () => {});
}

function enqueueFinalCheck(tokenAtEnqueue) {
  const run = checkChain
    .then(() => runCheck("final", tokenAtEnqueue), () => runCheck("final", tokenAtEnqueue));
  checkChain = run.then(() => {}, () => {});
}

async function runCheck(kind, tokenAtEnqueue) {
  const drop = () => tokenAtEnqueue !== lastCheckToken || (kind === "periodic" && !recordingActive);
  if (drop() || !recordingScript) return;
  const script = recordingScript;
  const chunks = [...createRecorder.chunks];
  if (!chunks.length) return;
  try {
    const audio = await blobToBase64(new Blob(chunks, { type: chunks[0]?.type || "audio/webm" }));
    if (drop()) return;                      // recording ended or restarted meanwhile
    const result = await api("api/check", { method: "POST", body: { script, audio }, timeoutMs: 60000 });
    if (drop()) return;                      // a late reply after recording ended is ignored
    applyCheck(result.heard, result.progress, result.done);
  } catch (error) {
    if (drop()) return;
    setStatus("heard-text", error.message, "bad");
  }
}

function applyCheck(heard, progress, done) {
  const percent = Math.round(progress * 100);
  $("check-progress").value = percent;
  $("progress-value").textContent = percent + "%";
  $("progress-text").textContent = done ? "Finished reading." : `Matched ${percent}% of the script.`;
  if (done) readingDone = true;
  const live = createRecorder.recorder?.state === "recording";
  const heardLine = heard ? `Heard: ${heard}` : "";
  if (done && live && $("auto-stop").checked && createRecorder.elapsedSeconds() >= MIN_VOICE_S) {
    setStatus("heard-text", (heardLine ? heardLine + " " : "") + "Stopping…");
    createRecorder.requestStop();
  } else {
    setStatus("heard-text", heardLine);
  }
}

function setRecordedAudio(blob) {
  clearPreview();
  previewUrl = URL.createObjectURL(blob);
  $("preview").src = previewUrl;
}

function clearPreview() {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = null;
  $("preview").removeAttribute("src");
  $("preview").load();
}

function resetRecording() {
  lastCheckToken++;
  clearPreview();
  createRecorder.chunks = [];
  recordingScript = "";
  recordedSeconds = 0;
  $("check-progress").value = 0;
  $("progress-value").textContent = "0%";
  $("progress-text").textContent = "Progress";
  setStatus("heard-text", "");
  $("record-clock").textContent = "0.0 s";
  $("record-clock").dataset.live = "false";
}

let recordingScript = "";
const scriptVersions = { "": 0, "imit-": 0 };

async function loadScript(prefix = "", fillText = false) {
  const version = ++scriptVersions[prefix];
  const previousText = $("speak-text").value;
  const el = $(prefix + "script-text");
  if (!prefix) {
    scriptText = "";
    lastCheckToken++;
    setCreateRecording(false);
  }
  el.textContent = "Loading a script…";
  try {
    const result = await api("api/script?seconds=15", { timeoutMs: 15000 });
    if (version !== scriptVersions[prefix]) return;
    if (prefix === "imit-") {
      imitScriptText = result.text;
      $("speak-text").placeholder = "";
      if (imitTextSource() === "random" && (fillText || !previousText) && $("speak-text").value === previousText) {
        $("speak-text").value = result.text;
      }
    } else {
      scriptText = result.text;
    }
    el.textContent = result.text;
  } catch (error) {
    if (version !== scriptVersions[prefix]) return;
    el.textContent = error.message;
    if (fillText) setStatus("speak-status", error.message, "bad");
    if (prefix === "imit-") { imitScriptText = ""; $("speak-text").placeholder = "Type the words to speak."; }
    else scriptText = "";
  } finally {
    if (!prefix && version === scriptVersions[prefix]) setCreateRecording(false);
  }
}

/* ---- Upload mode (Create) ---- */

async function handleUpload() {
  clearError();
  const version = ++uploadVersion;
  $("transcript").value = "";
  const file = $("audio-file").files[0];
  if (!file) {
    clearPreview();
    setStatus("upload-status", "Choose a recording file first.");
    return;
  }
  const identity = identityVersion;
  const current = () => version === uploadVersion && identity === identityVersion;
  const previousText = $("transcript").value;
  setRecordedAudio(file);
  setStatus("upload-status", "Reading and drafting the transcript…");
  try {
    const audio = await blobToBase64(file);
    if (!current()) return;
    const result = await api("api/transcribe", { method: "POST", body: { audio }, timeoutMs: 150000 });
    if (!current()) return;
    if (captureMode === "upload") {
      if ($("transcript").value === previousText) $("transcript").value = result.text;
    } else if (transcripts.upload === previousText) {
      transcripts.upload = result.text;
    }
    setStatus("upload-status", "Transcript drafted. Edit it if needed, then save.", "ok");
  } catch (error) {
    if (current()) setStatus("upload-status", error.message, "bad");
  }
}

/* ---- Voices list ---- */

let voices = [];
let voicesVersion = 0;

async function refreshVoices() {
  const version = ++voicesVersion;
  clearError();
  try {
    const result = await api("api/voices", { timeoutMs: 20000 });
    if (version !== voicesVersion) return;
    voices = Array.isArray(result.voices) ? result.voices : [];
    renderVoices();
    renderVoiceSelect();
  } catch (error) {
    if (version !== voicesVersion) return;
    const empty = $("voices-empty");
    empty.hidden = false;
    empty.textContent = error.message;
  }
}

function renderVoices() {
  const list = $("voices-list");
  list.replaceChildren();
  $("voices-empty").hidden = voices.length > 0;
  if (!voices.length) $("voices-empty").textContent = "No impersonators yet. Record or upload a voice above.";
  for (const voice of voices) {
    const item = document.createElement("li");
    const nameLine = document.createElement("span");
    nameLine.className = "voice-name";
    const name = document.createElement("span");
    name.textContent = voice.name;                 // server text via textContent only
    nameLine.append(name);
    if (voice.preset) {
      const chip = document.createElement("span");
      chip.className = "preset-chip";
      chip.textContent = "Built in";
      nameLine.append(chip);
    }
    const desc = document.createElement("span");
    desc.className = "voice-desc";
    desc.textContent = [voice.description, formatSeconds(voice.duration_s)].filter(Boolean).join(" · ");
    item.append(nameLine, desc);
    if (!voice.preset) {                           // built-in characters have no Delete button
      const del = document.createElement("button");
      del.type = "button";
      del.className = "small";
      del.textContent = "Delete";
      del.setAttribute("aria-label", `Delete impersonator ${voice.name}`);
      del.addEventListener("click", () => openDeleteDialog(voice.name));
      item.append(del);
    }
    list.append(item);
  }
}

function renderVoiceSelect() {
  const select = $("voice-select");
  const previous = select.value;
  select.replaceChildren();
  if (!voices.length) {
    const option = document.createElement("option");
    option.value = "";
    option.disabled = true;
    option.textContent = "No impersonators available";
    select.append(option);
    return;
  }
  for (const voice of voices) {
    const option = document.createElement("option");
    option.value = voice.name;
    option.textContent = voice.name + (voice.preset ? " (built in)" : "");
    select.append(option);
  }
  select.value = voices.some((v) => v.name === previous) ? previous : voices[0].name;
}

/* ---- Delete dialog (Cancel has focus; presets never get here) ---- */

let deleteName = "";

function openDeleteDialog(name) {
  deleteName = name;
  $("delete-text").textContent =
    `Delete the impersonator “${name}”? Speech already generated stays yours, but the voice cannot be used again.`;
  $("delete-dialog").showModal();
}

$("delete-cancel").addEventListener("click", () => $("delete-dialog").close());
$("delete-dialog").addEventListener("cancel", (event) => {
  if ($("delete-confirm").disabled) event.preventDefault();
});
$("delete-confirm").addEventListener("click", async () => {
  const button = $("delete-confirm");
  const name = deleteName;
  const identity = identityVersion;
  button.disabled = true;
  $("delete-cancel").disabled = true;
  try {
    const result = await api(`api/voices/${encodeURIComponent(name)}`, { method: "DELETE", timeoutMs: 20000 });
    if (identity !== identityVersion) return;
    $("delete-dialog").close();
    $("refresh-voices").focus();
    setStatus("save-status", result.message || `Deleted ${name}.`, "ok");
    await refreshVoices();
  } catch (error) {
    if (identity !== identityVersion) return;
    $("delete-dialog").close();
    setStatus("save-status", error.message, "bad");
  } finally {
    button.disabled = false;
    $("delete-cancel").disabled = false;
    deleteName = "";
  }
});

/* ---- Save impersonator ---- */

async function saveImpersonator() {
  if (saving) return;
  clearError();
  const nameField = $("impersonator-name");
  const name = nameField.value.trim();
  if (!nameField.checkValidity()) {
    nameField.setAttribute("aria-invalid", "true");
    setStatus("save-status", "Give a name of 1–20 characters: letters, digits, _ . - starting with a letter or digit.", "bad");
    nameField.focus();
    return;
  }
  nameField.removeAttribute("aria-invalid");
  if (!$("consent").checked) {
    setStatus("save-status", "The speaker must agree before a voice can be copied.", "bad");
    $("consent").focus();
    return;
  }
  const source = document.querySelector('input[name="capture-mode"]:checked').value;
  let blob;
  let transcript = $("transcript").value.trim();
  if (source === "record") {
    const chunks = createRecorder.chunks;
    if (!chunks.length) {
      setStatus("save-status", "Record a voice first, or switch to Upload.", "bad");
      return;
    }
    if (recordedSeconds < MIN_VOICE_S) {
      setStatus("save-status", `The recording is ${recordedSeconds.toFixed(1)} s; a voice needs at least ${MIN_VOICE_S} s.`, "bad");
      return;
    }
    blob = new Blob(chunks, { type: chunks[0]?.type || "audio/webm" });
    if (!transcript) transcript = recordingScript;
  } else {
    const file = $("audio-file").files[0];
    if (!file) {
      setStatus("save-status", "Choose a recording file first, or switch to Record.", "bad");
      return;
    }
    blob = file;
  }
  const identity = identityVersion;
  const originalTranscript = $("transcript").value;
  saving = true;
  uploadVersion++;
  setStatus("upload-status", "");
  for (const field of document.querySelectorAll('input[name="capture-mode"], #audio-file, #transcript, #impersonator-name, #consent')) {
    field.disabled = true;
  }
  setCreateRecording(false);
  setStatus("save-status", "Storing the impersonator…");
  try {
    const audio = await blobToBase64(blob);
    if (identity !== identityVersion) return;
    const body = { name, audio, consent: true };
    if (transcript) body.transcript = transcript;
    const result = await api("api/voices", { method: "POST", body, timeoutMs: 300000 });
    if (identity !== identityVersion) return;
    setStatus("save-status", result.message || `Saved ${result.name}.`, "ok");
    $("impersonator-name").value = "";
    $("consent").checked = false;
    if ($("transcript").value === originalTranscript) $("transcript").value = "";
    transcripts[source] = "";
    if (source === "upload") $("audio-file").value = "";
    setStatus("upload-status", "");
    if (source === "record") resetRecording();
    else clearPreview();
    await refreshVoices();
  } catch (error) {
    if (identity === identityVersion) setStatus("save-status", error.message, "bad");
  } finally {
    saving = false;
    for (const field of document.querySelectorAll('input[name="capture-mode"], #audio-file, #transcript, #impersonator-name, #consent')) {
      field.disabled = false;
    }
    setCreateRecording(false);
  }
}

/* ---- Do Imitation ---- */

let imitationVersion = 0;
let imitationMode = "random";
const imitationDrafts = { random: "", record: "", type: "" };
let speakAbort = null;
let speakTick = null;
let speakStart = 0;
let speakVersion = 0;
let resultUrl = null;

async function startImitRecording() {
  if (imitationRecorder.pending) return;
  clearError();
  setStatus("imit-record-status", "Waiting for microphone access…");
  imitationVersion++;
  $("imit-record-btn").setAttribute("aria-disabled", "true");
  try {
    if (!await imitationRecorder.start()) return;
  } catch (error) {
    setImitRecording(false);
    setStatus("imit-record-status", error.message, "bad");
    return;
  }
  setImitRecording(true);
  setStatus("imit-record-status", "");
}

function setImitRecording(on) {
  const moveFocus = document.activeElement === $(on ? "imit-record-btn" : "imit-stop-btn");
  $("imit-record-btn").setAttribute("aria-disabled", "false");
  $("imit-record-btn").hidden = on;
  $("imit-stop-btn").hidden = !on;
  if (moveFocus) $(on ? "imit-stop-btn" : "imit-record-btn").focus();
}

async function onImitRecordingStopped(seconds) {
  setImitRecording(false);
  stopClock($("imit-record-clock"), seconds);
  if (!imitationRecorder.chunks.length) {
    setStatus("imit-record-status", "Nothing was recorded. Try again.", "bad");
    return;
  }
  const version = ++imitationVersion;
  const current = () => version === imitationVersion;
  const previousText = $("speak-text").value;
  const blob = new Blob(imitationRecorder.chunks, { type: imitationRecorder.chunks[0].type || "audio/webm" });
  imitationRecorder.chunks = [];
  setStatus("imit-record-status", "Transcribing…");
  try {
    const audio = await blobToBase64(blob);
    if (!current()) return;
    const result = await api("api/transcribe", { method: "POST", body: { audio }, timeoutMs: 150000 });
    if (!current()) return;
    if ($("speak-text").value === previousText) $("speak-text").value = result.text;
    setStatus("imit-record-status", "Transcribed. Edit the words if you like, then Speak.", "ok");
  } catch (error) {
    if (current()) setStatus("imit-record-status", error.message, "bad");
  }
}

function imitTextSource() {
  return document.querySelector('input[name="text-source"]:checked').value;
}

function onImitSourceChange() {
  const source = imitTextSource();
  const field = $("speak-text");
  imitationDrafts[imitationMode] = field.value;
  imitationMode = source;
  imitationVersion++;
  if (source !== "record") {
    stopOtherRecordings("create-panel");
    setStatus("imit-record-status", "");
  }
  $("imit-record-box").hidden = source !== "record";
  $("type-note").hidden = source !== "type";
  $("dice-btn").hidden = source !== "random";
  field.value = imitationDrafts[source] || (source === "random" ? imitScriptText : "");
}

async function imitNewScript() {
  await loadScript("imit-", true);
}

async function speak() {
  if (speakAbort) return;
  clearError();
  const voice = $("voice-select").value;
  const text = $("speak-text").value.trim();
  if (!voice) {
    setStatus("speak-status", "Pick an impersonator first.", "bad");
    return;
  }
  if (!text) {
    setStatus("speak-status", "Give the words to speak.", "bad");
    $("speak-text").focus();
    return;
  }
  const button = $("speak-btn");
  const moveFocus = document.activeElement === button;
  button.disabled = true;
  button.querySelector("span").textContent = "Generating…";
  $("speak-cancel").hidden = false;
  if (moveFocus) $("speak-cancel").focus();
  const clock = $("speak-clock");
  clock.textContent = "0 s";
  clock.hidden = false;
  clock.dataset.live = "true";
  speakStart = performance.now();
  const version = ++speakVersion;
  speakAbort = new AbortController();
  setStatus("speak-status", "Generating speech. This can take minutes.");
  speakTick = setInterval(() => {
    const elapsed = Math.floor((performance.now() - speakStart) / 1000);
    clock.textContent = elapsed >= 60 ? `${Math.floor(elapsed / 60)} m ${elapsed % 60} s` : `${elapsed} s`;
  }, 1000);
  try {
    const result = await api("api/speak", { method: "POST", body: { text, voice }, signal: speakAbort.signal, timeoutMs: 0 });
    if (version !== speakVersion) return;
    setStatus("speak-status", "Speech generated. Loading audio…");
    const blob = await fetchFile(`api/files/${encodeURIComponent(result.file_id)}`, speakAbort.signal);
    if (version !== speakVersion) return;
    showResult(result, blob);
    setStatus("speak-status", result.message || "Speech ready.", "ok");
  } catch (error) {
    if (version !== speakVersion) return;
    if (error.name === "AbortError") setStatus("speak-status", "Generation cancelled.");
    else setStatus("speak-status", error.message, "bad");
  } finally {
    if (version === speakVersion) endSpeakBusy();
  }
}

function endSpeakBusy() {
  const moveFocus = document.activeElement === $("speak-cancel");
  clearInterval(speakTick);
  speakTick = null;
  speakAbort = null;
  $("speak-btn").disabled = false;
  $("speak-btn").querySelector("span").textContent = "Speak";
  $("speak-cancel").hidden = true;
  if (moveFocus) $("speak-btn").focus();
  const clock = $("speak-clock");
  clock.hidden = true;
  clock.dataset.live = "false";
}

function clearResult() {
  if (resultUrl) URL.revokeObjectURL(resultUrl);
  resultUrl = null;
  $("result-audio").removeAttribute("src");
  $("result-audio").load();
  $("result-download").removeAttribute("href");
  $("result-box").hidden = true;
}

function showResult(result, blob) {
  clearResult();
  $("result-box").hidden = false;
  $("result-meta").textContent =
    `${result.voice} · ${formatSeconds(result.duration_s)} · ${(result.size_bytes / 1024).toFixed(0)} kB`;
  resultUrl = URL.createObjectURL(blob);
  $("result-audio").src = resultUrl;
  $("result-download").href = resultUrl;
  $("result-download").download = `mimic-${result.voice}.mp3`;
}

function cancelSpeak() {
  speakVersion++;
  speakAbort?.abort();
  endSpeakBusy();
  setStatus("speak-status", "Stopped waiting for speech.");
}

/* ---- Wire up ---- */

$("new-script").addEventListener("click", () => loadScript());
$("record-btn").addEventListener("click", startCreateRecording);
$("stop-btn").addEventListener("click", stopCreateRecording);
$("audio-file").addEventListener("change", handleUpload);
$("save-btn").addEventListener("click", saveImpersonator);
$("refresh-voices").addEventListener("click", refreshVoices);
$("impersonator-name").addEventListener("blur", () => {
  const field = $("impersonator-name");
  if (field.value && !field.checkValidity()) field.setAttribute("aria-invalid", "true");
  else field.removeAttribute("aria-invalid");
});
for (const input of document.querySelectorAll('input[name="capture-mode"]')) {
  input.addEventListener("change", () => {
    if (captureMode === input.value) return;
    if (input.value === "upload") stopOtherRecordings("imitate-panel");
    lastCheckToken++;
    transcripts[captureMode] = $("transcript").value;
    captureMode = input.value;
    $("transcript").value = transcripts[captureMode];
    const chunks = createRecorder.chunks;
    const blob = captureMode === "upload" ? $("audio-file").files[0] :
      chunks.length && new Blob(chunks, { type: chunks[0].type || "audio/webm" });
    if (blob) setRecordedAudio(blob);
    else clearPreview();
    $("record-box").hidden = input.value !== "record";
    $("upload-box").hidden = input.value !== "upload";
  });
}

$("dice-btn").addEventListener("click", imitNewScript);
$("imit-new-script").addEventListener("click", imitNewScript);
$("imit-record-btn").addEventListener("click", startImitRecording);
$("imit-stop-btn").addEventListener("click", () => imitationRecorder.requestStop());
for (const input of document.querySelectorAll('input[name="text-source"]')) {
  input.addEventListener("change", onImitSourceChange);
}
$("speak-btn").addEventListener("click", speak);
$("speak-cancel").addEventListener("click", cancelSpeak);

/* Identity: the token lives in this tab's memory only. */
try { $("username").value = localStorage.getItem("mimic-username") || ""; } catch { /* private mode */ }
$("username").addEventListener("input", invalidateIdentity);
$("username").addEventListener("change", () => {
  try { localStorage.setItem("mimic-username", $("username").value.trim()); } catch { /* private mode */ }
  reloadIdentity();
});
$("token").addEventListener("input", (event) => {
  token = event.target.value.trim();
  invalidateIdentity();
});
$("token").addEventListener("change", reloadIdentity);

function invalidateIdentity() {
  identityVersion++;
  voicesVersion++;
  uploadVersion++;
  imitationVersion++;
  lastCheckToken++;
  stopOtherRecordings();
  if (speakAbort) cancelSpeak();
  $("delete-dialog").close();
  voices = [];
  renderVoices();
  renderVoiceSelect();
  $("voices-empty").textContent = "Refresh to load impersonators for these credentials.";
  clearResult();
  for (const id of ["speak-status", "save-status", "upload-status", "imit-record-status"]) setStatus(id, "");
}

function reloadIdentity() {
  refreshVoices();
  if (!scriptText) loadScript();
  if (imitScriptLoaded && !imitScriptText) loadScript("imit-");
}

function stopOtherRecordings(activePanel) {
  if (activePanel !== "create-panel" && (createRecorder.pending || createRecorder.recorder)) {
    createRecorder.abort();
    finishCreateCapture();
    setStatus("heard-text", "Recording discarded.");
  }
  if (activePanel !== "imitate-panel" && (imitationRecorder.pending || imitationRecorder.recorder)) {
    imitationRecorder.abort();
    setImitRecording(false);
    stopClock($("imit-record-clock"), 0);
    setStatus("imit-record-status", "Recording discarded.");
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") stopOtherRecordings();
});
window.addEventListener("pagehide", (event) => {
  stopOtherRecordings();
  if (speakAbort) cancelSpeak();
  if (!event.persisted) {
    clearPreview();
    clearResult();
  }
});

/* ---- Start ---- */
selectTab(tabs[0]);
loadScript();
refreshVoices();
