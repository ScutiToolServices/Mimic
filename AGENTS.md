# Mimic

Consent-based voice impersonation: the package `scuti_mimic` and the service `scuti_mimic.service` (port 29404).

## Agent instructions

This file is the instruction file. `CLAUDE.md` only imports `@AGENTS.md`.

## Commands

- Windows: set `UV_CACHE_DIR=D:/.uv-cache`.
- Install: `uv sync --extra service` (add `--extra builtin` for the local models).
- Test: `uv run --no-sync pytest -q` (fake models, real ffmpeg).
- Run: `run.bat run`, or `python -m scuti_mimic.service --dotenv`.

## Rules

- First-run admin setup requires the code from the startup log. Keep `/api` and `/mcp` closed until setup completes, then require caller tokens even on loopback. `reset-password` must use the same state folder as the service.
- Follow the `tool-service-build` skill. Shared admin, tokens, runtime and identity come from ToolCommon; never copy them.
- The package never imports the service, ToolCommon or a web server, and imports torch and faster-whisper only inside
  methods. The service holds no tool logic.
- Built-in models come from ModelLibraries (`scuti_tts_audio8`, `scuti_stt_whisper`), pinned in `pyproject.toml`, and
  never download on their own.
- Consent must be literal `true` and is stored with the recording. Never add a way to hide that output is synthetic.
- One user never reaches another's voices or audio. Names and owners are hashed in file paths.
- Error messages never contain paths, addresses, tokens or another service's text.
- The studio page: no build step, no inline script or style, server text inserted as text only.
- `presets/*.wav` are made by `tools/make_presets.py` (Paradee).
- A release ships package and service together (`tools/publish_live.py --release`); publish only when asked.
- Behaviour changes update README, deployment.md, docs/, `.env.example`, this file and CHANGELOG in the same commit.
- Commit with `214214011+scutiii2@users.noreply.github.com`.
