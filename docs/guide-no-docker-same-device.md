# Mimic: without Docker, on Windows

Needs uv (`winget install astral-sh.uv`) and ffmpeg on PATH.

`run.bat run` installs both extras (PyTorch with CUDA is several GB), loads `.env` and starts the service on
`http://127.0.0.1:29404`. For a smaller install that only connects to model servers:

```bash
uv sync --python 3.12 --extra service
uv run --no-sync python -m scuti_mimic.service --dotenv
```

Complete [admin setup](guide-web-ui.md#admin-setup) with the code from the console.

Stop with Ctrl+C. Settings are listed in [guide-docker-same-device.md](guide-docker-same-device.md#settings).

## Tests

```bash
uv sync --extra service
uv run --no-sync pytest -q
```

They use fake models and need ffmpeg.
