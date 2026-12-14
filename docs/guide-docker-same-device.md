# Mimic: Docker on this PC

Needs Docker with Compose v2 and the `citadel_core` network (`docker network create citadel_core`).

## Settings

`.env` beside `docker-compose.yml` (copy `.env.example`) holds only what the admin page cannot change:

| Variable | Default | Effect |
|---|---|---|
| `SERVICE_ADMIN_PASSWORD` | empty | Unlocks `/admin/` and turns token checks on. Required for Docker and any non-loopback address. |
| `SERVICE_HOST` / `SERVICE_PORT` | `127.0.0.1` / `29404` | Listen address outside Docker. |
| `SERVICE_BIND` | `0.0.0.0` | Docker only: address the port is published on. A loopback value hides it from ServiceHub. |
| `BUILTIN` | `1` | Docker only: `0` leaves the built-in models (and PyTorch) out of the image. |

Limits, timeout, storage, data folder and model addresses are set on the admin page.

## Start

With an NVIDIA GPU (needed for the built-in voice model):

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

Without one, set `BUILTIN=0` or keep it and only connect voice cloning elsewhere:

```bash
docker compose up -d --build
```

Then open `/admin/`, press **Download** for the built-ins or save model addresses, and make a token per caller. From
inside the container a server on this PC is `http://host.docker.internal:<port>`, not `127.0.0.1`.

Open the studio at `http://127.0.0.1:29404/studio`. The microphone only works on `localhost` or https.

## Updating

`docker compose up -d --build` (add the GPU file as before). Voices, audio, weights and settings stay in the
`mimic_data` volume.

## Problems

| Symptom | Likely cause |
|---|---|
| "needs an NVIDIA GPU" | Started without `docker-compose.gpu.yml`, or no GPU. Connect voice cloning elsewhere. |
| "weights are missing" | Press **Download** on the admin page. |
| 401 | No token, a wrong token, or no `X-Requester-Username`. |
| No microphone in the studio | Plain http on another host, or framed without permission. Upload a file instead. |
| Refuses to start | Non-loopback address with no `SERVICE_ADMIN_PASSWORD`. |
