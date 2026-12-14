# Mimic: the web pages

## Studio (`/studio`)

Enter a username, and a token when the service has an admin password. The token stays in the tab's memory.

**Create Impersonator:** read the shown script aloud (recording stops when you finish, or at 29.5 s), or upload a file.
Check the transcript, name it, confirm the speaker agreed, and save. Your impersonators are listed below.

**Do Imitation:** pick an impersonator, then use a random script, record words to be transcribed, or type them. Press
**Speak**; a long generation shows the elapsed time. Play or download the MP3.

## Admin (`/admin/`)

Shown only when `SERVICE_ADMIN_PASSWORD` is set. It has caller tokens, the two model slots (empty runs the built-in;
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
