# Deploying Mimic

One service on port 29404. The built-in voice model needs an NVIDIA GPU; without one, connect a model server on the
admin page.

| Path | Guide |
|---|---|
| Docker Desktop on this PC | [guide-docker-same-device.md](docs/guide-docker-same-device.md) |
| Docker on another always-on machine | [guide-docker-deployment-device.md](docs/guide-docker-deployment-device.md) |
| Directly on Windows, no Docker | [guide-no-docker-same-device.md](docs/guide-no-docker-same-device.md) |

The pages are covered in [guide-web-ui.md](docs/guide-web-ui.md).

## Releases

One `VERSION` (matching `pyproject.toml`) covers the package and the service. `run.bat`, **Publish a release** builds the
wheel and the service ZIP as a dry run, asks, then publishes them to a GitHub Release and moves the `release` branch.
It needs committed and pushed `main`, the four preset recordings, `uv` and a signed-in `gh`.
