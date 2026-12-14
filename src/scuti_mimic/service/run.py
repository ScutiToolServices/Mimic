"""python -m scuti_mimic.service"""
import sys
from pathlib import Path

import uvicorn
from scuti_tool_common.runtime import load_env_file

from .app import build_app
from .config import load_settings
from .options import make_config


def serve(app, *, show_admin: bool, **options) -> None:
    """uvicorn.run, plus the admin page link under uvicorn's own "running on" line."""

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            host = "127.0.0.1" if self.config.host in ("0.0.0.0", "::") else self.config.host
            if self.started and show_admin:
                print(f"INFO:     Admin page: http://{host}:{self.config.port}/admin/", flush=True)

    Server(uvicorn.Config(app, **options)).run()


def main() -> None:
    if "--dotenv" in sys.argv[1:]:
        env_file = Path.cwd() / ".env"
        if env_file.is_file():
            names = load_env_file(env_file)
            print(f".env: loaded {', '.join(names) or 'no variables'} (names only; a real environment variable wins)", flush=True)
        else:
            print(".env: no file in the service folder", flush=True)
    settings = load_settings()
    if settings.exposed_without_auth:
        sys.exit("Mimic refuses to start: SERVICE_HOST is not a loopback address and SERVICE_ADMIN_PASSWORD is empty (it unlocks the token page).")
    config = make_config(settings)
    serve(
        build_app(settings, config=config),
        show_admin=config is not None,
        host=settings.host,
        port=settings.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
