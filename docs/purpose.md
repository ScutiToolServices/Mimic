# Purpose

**Kind:** voice recording (+ text) → MP3 file

**Tags:** `gpu`, `mcp`, `http`, `ffmpeg`, `voice-cloning`

| | |
|---|---|
| Input | To make an impersonator: a name, 5 to 30 s of one consenting speaker, optionally the transcript, and `consent: true`. To speak: text and a voice. |
| Output | An MP3 private to the user (`file_id`, `duration_s`, `size_bytes`). |
| Needs | Nothing else with the built-ins (Audio8 on an NVIDIA GPU, Whisper on CPU), or a LocalRouter / compatible server per slot. |
| Runs on | NVIDIA GPU for the built-in voice model; CPU only when voice cloning is connected elsewhere. |

**Use for:** consent-based voice impersonation.
**Not for:** plain text to speech with stock voices (see `Bard`), or copying anyone without their consent.
