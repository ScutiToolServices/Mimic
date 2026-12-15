# Mimic: the web pages

## Admin setup

Open `http://127.0.0.1:29404/admin/` and enter the `Admin setup code` from the startup log to set the first password. For Docker, read the log with `docker compose logs mimic`. If you started Compose with the GPU override, use the same `-f` flags for `logs` and `exec`. Keep the code private. Then sign in with the password you set.

The password hash lives in `admin.db` beside the caller token store. Keep the state folder or Docker volume when upgrading. Upgrading from 2.x requires setup once; existing tokens, settings, connections and files stay in place.

To run `reset-password` on Windows, choose **Reset the admin password** in `run.bat` (`run.bat reset`). For a running Docker service, select Docker in the reset menu or run this in its Compose directory:

```bash
docker compose exec mimic python -m scuti_mimic.service.reset_password
```

Reload `/admin/` and enter the new setup code from the command output. This clears only the admin password. If the service restarts before setup completes, use the latest code from the startup log instead.

`/api` and `/mcp` stay closed until setup is complete. Then each caller must send a token from **Access tokens** in `X-Internal-Token`, even on loopback. `/health` does not need a token.

## Studio (`/studio`)

Enter a username and a token. The token stays in the tab's memory.

**Create Impersonator:** read the shown script aloud (recording stops when you finish, or at 29.5 s), or upload a file.
Check the transcript, name it, confirm the speaker agreed, and save. Your impersonators are listed below.

**Do Imitation:** pick an impersonator, then use a random script, record words to be transcribed, or type them. Press
**Speak**; a long generation shows the elapsed time. Play or download the MP3.

## Admin (`/admin/`)

On first run, enter the setup code from the startup log and choose an admin password. It has caller tokens, the two model slots (empty runs the built-in;
an address such as `http://127.0.0.1:29656` uses LocalRouter), OpenAI can take over speech to text only, with a model name; **Download** for built-in weights, settings and usage.

| Setting | Default |
|---|---|
| Largest upload (MB) | 20 |
| Most transcript characters | 5000 |
| Job time limit (seconds) | 1800 |
| Keep generated audio (hours) | 24 |
| Generated audio per user (MB) | 200 |
| Most voices per user | 50 |
| Admitted jobs at once (restart) | 4 |
| Data folder (restart) | `.data` (`/data` in Docker) |

Each can start from an environment variable `SERVICE_` + `MAX_UPLOAD_MB`, `MAX_CHARS`, `TIMEOUT_S`, `TTL_HOURS`,
`QUOTA_MB`, `MAX_VOICES`, `MAX_JOBS`, `DATA_DIR`; `SERVICE_FFMPEG` points at ffmpeg.
