# Mimic: Docker on a deployment machine

## 1. Publish the code (from your PC)

Commit and push `main`, then `run.bat`, **Deploy**. Publish copies the deploy files to the `live` branch; push `.env`
copies yours over ssh. Your target goes in the git-ignored `tools\deploy.local.ini` (copy
`tools\deploy.local.example.ini`).

## 2. First time on the machine

```bash
git clone -b live https://github.com/ScutiToolServices/Mimic.git
cd Mimic
docker compose up -d --build
```

Add `-f docker-compose.yml -f docker-compose.gpu.yml` when it has an NVIDIA GPU. Settings are listed in
[guide-docker-same-device.md](guide-docker-same-device.md#settings).

Complete [admin setup](guide-web-ui.md#admin-setup) with the code from the container log.

## Updating

`git pull`, then the same `docker compose` command.
