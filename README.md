# Mimic

Consent-based voice impersonation: make an impersonator from a short recording, then have it speak any text.
It ships as a Python package (`scuti_mimic`) and as a self-hosted service (port **29404**) with MCP tools, an HTTP API,
a studio page and an admin page.

**Speaker consent is required.** `consent: true` states that the recorded speaker agreed to have their voice copied.
Mimic stores that statement with the recording; it cannot check it. All output is synthetic speech.

## Models

| Job | Built-in (default) | Or connect |
|---|---|---|
| Voice cloning | Audio8-TTS-Realistic-Air (needs an NVIDIA GPU) | LocalRouter or a compatible `/v1/audio/speech` |
| Speech to text | Whisper base.en (CPU, English) | LocalRouter or a compatible `/v1/audio/transcriptions`, or OpenAI |

Built-in weights are never downloaded on their own. Press **Download** on the admin page, or call `Mimic.download()`.

## Run the service

Needs [uv](https://docs.astral.sh/uv/) and ffmpeg.

```bat
run.bat
```

Choose **Run here** (or `run.bat run`). The builtin extra pulls PyTorch with CUDA, several GB on first run. Then open:

- Studio: `http://127.0.0.1:29404/studio` (make impersonators, speak with them)
- Admin: `http://127.0.0.1:29404/admin/` (see [admin setup](docs/guide-web-ui.md#admin-setup) for first-run setup and `reset-password`)
- Health: `http://127.0.0.1:29404/health`

Without the built-ins: `uv sync --extra service`, then `uv run --no-sync python -m scuti_mimic.service --dotenv`, and save
model addresses on the admin page. Docker: see [deployment.md](deployment.md).

## Use the package

Install the wheel from a GitHub release with the `builtin` extra. PyTorch comes from the CUDA index, so your project
needs the same `[[tool.uv.index]]` and `[tool.uv.sources]` entries as this `pyproject.toml`.

```python
import asyncio
from pathlib import Path
from scuti_mimic import Mimic

async def main():
    mimic = Mimic(models_dir="models", voices_dir="voices")
    await mimic.download()
    try:
        await mimic.create("ann", "Me", Path("me.wav").read_bytes(), consent=True)
        speech = await mimic.speak("ann", "Hello there.", "Me")
        Path("hello.wav").write_bytes(speech.wav)
    finally:
        await mimic.close()

asyncio.run(main())
```

`HttpCloner` and `HttpTranscriber` replace the built-ins; any object with the same methods works.

## MCP tools

| Tool | Does |
|---|---|
| `tool_mimic_cloneVoice(name, audio, consent, transcript?)` | Save an impersonator |
| `tool_mimic_listVoices()` | Built-in characters and your own |
| `tool_mimic_speak(text, voice)` | Make an MP3; returns `file_id` |
| `tool_mimic_deleteVoice(name)` | Delete one of yours |

The user is taken from `_meta.requester`, as Armory forwards it.

## HTTP API

Send `X-Requester-Username` and `X-Internal-Token`. `/api` and `/mcp` answer 403 until first-run setup is done, then require a caller token. `audio` is the recording file as base64.

| Route | Body | Reply |
|---|---|---|
| `GET /health` (no token) | | `{ok, ready}` |
| `GET /api/script?seconds=15` | | `{text, estimated_seconds}` (10 to 30 s) |
| `POST /api/transcribe` | `{audio}` | `{text}` |
| `POST /api/check` | `{script, audio}` | `{heard, progress, done}` |
| `GET /api/voices` | | `{voices: [...]}` |
| `POST /api/voices` | `{name, audio, consent, transcript?}` | `{name, transcript, duration_s, message}` |
| `DELETE /api/voices/{name}` | | `{name, message}` |
| `POST /api/speak` | `{text, voice}` | `{file_id, voice, duration_s, size_bytes, message}` |
| `GET /api/files/{file_id}` | | the MP3, only for its owner |

Errors are `{error, message}`: 400 bad input, 401 no user or token, 404, 409 name taken, 413 too large or storage full,
422 bad body, 429 busy, 503 model unavailable.

## Rules for voices

- A recording is 5 to 30 seconds of one speaker, up to 20 MB, in any format ffmpeg can read from a stream (some M4A
  files cannot).
- The transcript is drafted when left blank, at most 2000 characters. Fix mistakes: the copy follows it.
- Names: 1 to 20 letters, digits, `_ . -`. `Marigold`, `Beatrix`, `Tobias` and `Rowan` are reserved for the built-in
  characters.
- Voices are private to the username that made them. The username is not verified: anyone holding a token can send any name.

## Upgrading from 1.x

2.0.0 is a rewrite. The KittenTTS 2 slot is gone, the two slots are now voice cloning and speech to text, the model
admin password is no longer used, and `SERVICE_TIMEOUT_SECONDS` is now `SERVICE_TIMEOUT_S`. Moving 1.x voices was not
tested; expect to record them again.
