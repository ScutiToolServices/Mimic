"""The Mimic server: HTTP and MCP service for consent-based voice impersonation."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from scuti_tool_common.admin import Backends, Slot, Usage, register, mount_admin
from scuti_tool_common.identity import owner_from_context
from scuti_tool_common.middleware import TokenMiddleware
from scuti_tool_common.runtime import Config
from scuti_tool_common.tokens import TokenStore

from scuti_mimic import AlreadyExists, EngineFailed, InvalidInput, NotFound, QuotaExceeded

from .backend import (
    MimicSelection, SPEECH_SLOT, TRANSCRIPTION_APIS, TRANSCRIPTION_SLOT, _ADDRESS_HINT,
    probe_speech, probe_transcription,
)
from .config import Settings
from .contract import (
    CloneResult,
    DeleteResult,
    SpeakResult,
    VoiceList,
)
from .errors import Busy, IdentityRequired, TooLarge
from .options import live as live_settings, make_config
from .service import MimicService
from .store import AudioStore

ICONS_DIR = Path(__file__).parent / "icons"   # this service's own icon overrides

INSTRUCTIONS = (
    "Clone voices only with the speaker's consent. Recordings are 5–30 seconds of one speaker, with an exact "
    "transcript, and generate speech in a consented voice. All voices are private to the requester. Audio is "
    "synthetic; generation can take minutes."
)

CONNECT = {
    "host": "mimic",
    "port": 29404,
    "paths": [
        {"label": "MCP, for Armory", "method": "POST", "path": "/mcp"},
        {"label": "Random script", "method": "GET", "path": "/api/script"},
        {"label": "Transcribe recording", "method": "POST", "path": "/api/transcribe"},
        {"label": "Check reading", "method": "POST", "path": "/api/check"},
        {"label": "List voices", "method": "GET", "path": "/api/voices"},
        {"label": "Clone a voice", "method": "POST", "path": "/api/voices"},
        {"label": "Delete a voice", "method": "DELETE", "path": "/api/voices/{name}"},
        {"label": "Speak in a voice", "method": "POST", "path": "/api/speak"},
        {"label": "Audio file", "method": "GET", "path": "/api/files/{file_id}"},
        {"label": "Health, no token", "method": "GET", "path": "/health"},
    ],
}

PLAYGROUND = {"operations": [{
    "label": "Clone a consented voice", "route": "/api/voices", "method": "POST", "encoding": "json", "response": "json",
    "fields": [
        {"key": "X-Requester-Username", "label": "Requester username", "type": "text", "location": "header",
         "required": True, "default": "playground"},
        {"key": "name", "label": "Voice name", "type": "text", "required": True, "placeholder": "e.g. demo voice"},
        {"key": "audio", "label": "Recording (base64 WAV, 5-30 s)", "type": "textarea", "required": True,
         "placeholder": "Base64 of a 5 to 30 second WAV file"},
        {"key": "consent", "label": "Speaker consented", "type": "checkbox", "required": True},
        {"key": "transcript", "label": "Transcript (drafted if blank)", "type": "textarea", "required": False},
    ],
    "followup": {"route": "/api/speak", "method": "POST", "bodyKeys": ["text", "voice"], "response": "json"},
    "help": "Record 5-30 seconds of one speaker, give consent, then generate speech in that voice.",
}]}


class PublicToolError(ToolError):
    """A message already sanitized by the Mimic service boundary."""


class SafeFastMCP(FastMCP):
    """Do not let framework validation errors echo tool arguments."""

    async def call_tool(self, name, arguments):
        try:
            return await super().call_tool(name, arguments)
        except Exception as error:
            cause = error
            while cause is not None:
                if isinstance(cause, PublicToolError):
                    raise ToolError(str(cause)) from None
                cause = cause.__cause__
            raise ToolError("Tool request failed. Check the tool name, required fields, types and limits.") from None


class CloneIn(BaseModel):
    model_config = {"extra": "forbid", "strict": True}

    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,19}$", description="Voice name, 1-20 ASCII chars.")
    audio: str = Field(description="Base64-encoded recording, 5-30 seconds.")
    consent: bool = Field(description="Must be true: the speaker agreed to voice cloning.")
    transcript: str | None = Field(default=None, description="Exact transcript, up to 2000 characters.")


class CheckIn(BaseModel):
    model_config = {"extra": "forbid", "strict": True}

    script: str
    audio: str


class SpeakIn(BaseModel):
    model_config = {"extra": "forbid", "strict": True}

    text: str
    voice: str


class TranscribeIn(BaseModel):
    model_config = {"extra": "forbid", "strict": True}

    audio: str


def _body_limit(settings: Settings) -> int:
    return 4 * ((settings.max_bytes + 2) // 3) + 65536


_ERRORS = {
    IdentityRequired: (401, "identity_required"),
    InvalidInput: (400, "invalid_input"),
    NotFound: (404, "not_found"),
    AlreadyExists: (409, "already_exists"),
    QuotaExceeded: (413, "quota_exceeded"),
    TooLarge: (413, "too_large"),
    ValidationError: (422, "invalid_request"),
    Busy: (429, "busy"),
    EngineFailed: (503, "engine_failed"),
    OSError: (503, "storage_unavailable"),
}
_HANDLED_ERRORS = tuple(_ERRORS)


def _public_error(error: Exception) -> tuple[int, dict]:
    status, code = next(value for kind, value in _ERRORS.items() if isinstance(error, kind))
    if isinstance(error, OSError):
        message = "Storage is unavailable. Try again shortly."
    elif isinstance(error, ValidationError):
        message = "Send a valid request body."
    else:
        message = str(error)
    return status, {"error": getattr(error, "code", code), "message": message}


async def bounded_body(request: Request, limit: int) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise TooLarge("Request body exceeds the size limit.")
        data.extend(chunk)
    return bytes(data)


def build_app(
    settings: Settings,
    mimic_factory: Callable[[], object] | None = None,
    config: Config | None = None,
) -> Starlette:
    """Build the service. A zero-argument factory can supply a Mimic for this app instance."""
    if settings.exposed_without_auth:
        raise ValueError("Mimic refuses to start: an exposed bind requires SERVICE_ADMIN_PASSWORD.")
    if not settings.admin_password.strip():
        config = None
    elif config is None:
        config = make_config(settings)
    base, settings = settings, live_settings(settings, config)
    backends = Backends(base.state_dir / "backends.json")
    tokens = TokenStore(base.state_dir / "tokens.json", "mimic_")
    usage = Usage()
    selection = MimicSelection(settings, backends, mimic_factory)
    store = AudioStore(base.data_dir / "speech", lambda: settings.ttl_hours * 3600, lambda: settings.quota_bytes)
    service = MimicService(settings, selection, store)
    mcp = SafeFastMCP(name="mimic", instructions=INSTRUCTIONS, host=settings.host, port=settings.port)

    @mcp.tool(
        meta={"keywords": ["voices", "list"],
              "display_label": "List your voices"},
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    async def tool_mimic_listVoices(ctx: Context = None) -> VoiceList:
        """List only the requester's voices, presets first."""
        owner = owner_from_context(ctx)
        try:
            async with usage.track(owner, "list"):
                return await service.voices(owner)
        except _HANDLED_ERRORS as error:
            _, body = _public_error(error)
            raise PublicToolError(body["message"]) from None

    @mcp.tool(
        meta={"keywords": ["clone", "voice", "consent"], "display_label": "Register consented voice"},
    )
    async def tool_mimic_cloneVoice(
        name: Annotated[str, Field(max_length=20, description="Private voice name, 1-20 ASCII name characters.")],
        audio: Annotated[str, Field(description="Base64-encoded recording, 5-30 seconds.")],
        consent: Annotated[bool, Field(strict=True, description="Must be true: speaker agreed to voice cloning.")],
        transcript: Annotated[str | None,
                               Field(max_length=2000, description="Exactly what the speaker says in the recording.")] = None,
        ctx: Context = None,
    ) -> CloneResult:
        """Register a private consented cloned voice from a recording and transcript."""
        owner = owner_from_context(ctx)
        try:
            async with usage.track(owner, "clone"):
                if ctx is not None:
                    await ctx.report_progress(0, 1, "Storing consented voice.")
                result = await service.create_voice(owner, name, audio, consent, transcript)
                if ctx is not None:
                    await ctx.report_progress(1, 1, "Voice stored.")
                return result
        except _HANDLED_ERRORS as error:
            _, body = _public_error(error)
            raise PublicToolError(body["message"]) from None

    @mcp.tool(
        meta={"keywords": ["delete", "voice"], "display_label": "Delete your cloned voice"},
        annotations=ToolAnnotations(destructiveHint=True),
    )
    async def tool_mimic_deleteVoice(
        name: Annotated[str, Field(max_length=20, description="Voice name.")],
        ctx: Context = None,
    ) -> DeleteResult:
        """Delete a consented cloned voice."""
        owner = owner_from_context(ctx)
        try:
            async with usage.track(owner, "delete"):
                return await service.delete_voice(owner, name)
        except _HANDLED_ERRORS as error:
            _, body = _public_error(error)
            raise PublicToolError(body["message"]) from None

    @mcp.tool(
        meta={"keywords": ["speak", "tts", "voice", "audio"], "display_label": "Generate speech"},
    )
    async def tool_mimic_speak(
        text: Annotated[str, Field(description="Text to speak; Markdown is stripped.")],
        voice: Annotated[str, Field(description="One of your consented cloned voice names.")],
        ctx: Context = None,
    ) -> SpeakResult:
        """Generate synthetic speech in a consented voice. Generation can take minutes."""
        owner = owner_from_context(ctx)
        try:
            async with usage.track(owner, "speak"):
                if ctx is not None:
                    await ctx.report_progress(0, 1, "Generating speech.")
                result = await service.speak(owner, text, voice)
                if ctx is not None:
                    await ctx.report_progress(1, 1, "Speech ready.")
                return result
        except _HANDLED_ERRORS as error:
            _, body = _public_error(error)
            raise PublicToolError(body["message"]) from None

    @mcp.custom_route("/health", methods=["GET"])
    async def health(request: Request) -> Response:
        try:
            async with asyncio.timeout(4.5):
                ready = bool(await service.ready())
        except (EngineFailed, OSError, TimeoutError):
            ready = False
        return JSONResponse({"ok": True, "ready": ready})

    @mcp.custom_route("/api/script", methods=["GET"])
    async def script_route(request: Request) -> Response:
        try:
            seconds = request.query_params.get("seconds")
            try:
                seconds_value = float(seconds) if seconds is not None else 15.0
            except ValueError:
                raise InvalidInput("Script length must be between 10 and 30 seconds.") from None
            result = await service.script(seconds_value)
            return JSONResponse(result)
        except _HANDLED_ERRORS as error:
            status, body = _public_error(error)
            return JSONResponse(body, status_code=status)

    @mcp.custom_route("/api/transcribe", methods=["POST"])
    async def transcribe_route(request: Request) -> Response:
        owner = request.headers.get("x-requester-username", "").strip()
        if not owner:
            return JSONResponse({"error": "identity_required", "message": "Send X-Requester-Username."}, status_code=401)
        try:
            data = await bounded_body(request, await asyncio.to_thread(_body_limit, settings))
            body = await asyncio.to_thread(TranscribeIn.model_validate_json, data)
            async with usage.track(owner, "transcribe"):
                result = await service.transcribe(owner, body.audio)
            return JSONResponse({"text": result.text})
        except _HANDLED_ERRORS as error:
            status, body = _public_error(error)
            return JSONResponse(body, status_code=status)

    @mcp.custom_route("/api/check", methods=["POST"])
    async def check_route(request: Request) -> Response:
        owner = request.headers.get("x-requester-username", "").strip()
        if not owner:
            return JSONResponse({"error": "identity_required", "message": "Send X-Requester-Username."}, status_code=401)
        try:
            data = await bounded_body(request, await asyncio.to_thread(_body_limit, settings))
            body = await asyncio.to_thread(CheckIn.model_validate_json, data)
            async with usage.track(owner, "check"):
                result = await service.check_reading(owner, body.script, body.audio)
            return JSONResponse({"heard": result.heard, "progress": result.progress, "done": result.done})
        except _HANDLED_ERRORS as error:
            status, body = _public_error(error)
            return JSONResponse(body, status_code=status)

    @mcp.custom_route("/api/voices", methods=["GET", "POST"])
    async def voices_route(request: Request) -> Response:
        owner = request.headers.get("x-requester-username", "").strip()
        if not owner:
            return JSONResponse({"error": "identity_required", "message": "Send X-Requester-Username."}, status_code=401)
        try:
            if request.method == "GET":
                result = await service.voices(owner)
                return JSONResponse({"voices": [v.model_dump() for v in result.voices]})
            data = await bounded_body(request, await asyncio.to_thread(_body_limit, settings))
            body = await asyncio.to_thread(CloneIn.model_validate_json, data)
            async with usage.track(owner, "clone"):
                result = await service.create_voice(owner, body.name, body.audio, body.consent, body.transcript)
            return JSONResponse({"name": result.name, "transcript": result.transcript,
                                 "duration_s": result.duration_s, "message": result.message})
        except _HANDLED_ERRORS as error:
            status, body = _public_error(error)
            return JSONResponse(body, status_code=status)

    @mcp.custom_route("/api/voices/{name}", methods=["DELETE"])
    async def delete_route(request: Request) -> Response:
        owner = request.headers.get("x-requester-username", "").strip()
        if not owner:
            return JSONResponse({"error": "identity_required", "message": "Send X-Requester-Username."}, status_code=401)
        try:
            async with usage.track(owner, "delete"):
                result = await service.delete_voice(owner, request.path_params["name"])
            return JSONResponse({"name": result.name, "message": result.message})
        except _HANDLED_ERRORS as error:
            status, body = _public_error(error)
            return JSONResponse(body, status_code=status)

    @mcp.custom_route("/api/speak", methods=["POST"])
    async def speak_route(request: Request) -> Response:
        owner = request.headers.get("x-requester-username", "").strip()
        if not owner:
            return JSONResponse({"error": "identity_required", "message": "Send X-Requester-Username."}, status_code=401)
        try:
            data = await bounded_body(request, settings.max_chars * 6 + 4096)
            body = SpeakIn.model_validate_json(data)
            async with usage.track(owner, "speak"):
                result = await service.speak(owner, body.text, body.voice)
            return JSONResponse({"file_id": result.file_id, "voice": result.voice,
                                 "duration_s": result.duration_s, "size_bytes": result.size_bytes,
                                 "message": result.message})
        except _HANDLED_ERRORS as error:
            status, body = _public_error(error)
            return JSONResponse(body, status_code=status)

    @mcp.custom_route("/api/files/{file_id}", methods=["GET"])
    async def audio_route(request: Request) -> Response:
        owner = request.headers.get("x-requester-username", "").strip()
        if not owner:
            return JSONResponse({"error": "identity_required", "message": "Send X-Requester-Username."}, status_code=401)
        try:
            stored = await service.get_audio(owner, request.path_params["file_id"])
        except _HANDLED_ERRORS as error:
            status, body = _public_error(error)
            return JSONResponse(body, status_code=status)
        if stored is None:
            return JSONResponse({"error": "not_found", "message": "That audio expired or does not exist."},
                                status_code=404)
        return FileResponse(stored.path, media_type="audio/mpeg", headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'inline; filename="mimic-{stored.file_id[:8]}.mp3"',
        })

    async def status() -> list[dict[str, str]]:
        _, speech_remote, transcription_remote = await selection.current()
        return [
            {"label": "Voice cloning", "value": "connected server" if speech_remote else "built-in model"},
            {"label": "Transcription", "value": "connected server" if transcription_remote else "built-in model"},
            {"label": "Speech", "value": "Synthetic; private to each user"},
        ]

    async def download_builtin() -> None:
        await service.download()

    if config is not None:
        register(
            mcp,
            connect=CONNECT,
            service="Mimic",
            admin_password=base.admin_password,
            usage=usage,
            backends=backends,
            tokens=tokens,
            status=status,
            playground=PLAYGROUND,
            slots=[
                Slot(SPEECH_SLOT, "Voice cloning",
                     "Empty runs the built-in Audio8 model (weights in the data folder's models/audio8). Or a "
                     "LocalRouter (or compatible) address.", probe_speech, _ADDRESS_HINT, local=True),
                Slot(TRANSCRIPTION_SLOT, "Transcription",
                     "Empty runs the built-in Whisper model. Or a LocalRouter (or compatible) or OpenAI.",
                     probe_transcription, _ADDRESS_HINT, local=True, apis=TRANSCRIPTION_APIS),
            ],
            download=download_builtin,
            config=config,
        )

    app = mcp.streamable_http_app()
    session_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: Starlette):
        await asyncio.to_thread(store.sweep)

        async def cleanup():
            while True:
                await asyncio.sleep(60)
                try:
                    await asyncio.to_thread(store.sweep)
                except OSError:
                    logging.getLogger(__name__).exception("Mimic expiry cleanup failed")

        task = asyncio.create_task(cleanup())
        try:
            async with session_lifespan(application) as state:
                yield state
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            await selection.close()

    app.router.lifespan_context = lifespan

    # Studio page: no token needed to load; assets served under /studio/.
    web_dir = Path(__file__).parent / "web"
    studio_files: dict[str, bytes] = {}
    for name in ("studio.html", "studio.js", "studio.css"):
        path = web_dir / name
        if path.is_file():
            studio_files[name] = path.read_bytes()

    async def studio_html(request: Request) -> Response:
        return Response(studio_files.get("studio.html", b""), media_type="text/html",
                        headers={"Cache-Control": "no-cache",
                                 "Content-Security-Policy": "default-src 'self'; media-src 'self' blob:"})

    async def studio_js(request: Request) -> Response:
        return Response(studio_files.get("studio.js", b""), media_type="application/javascript",
                        headers={"Cache-Control": "no-cache",
                                 "Content-Security-Policy": "default-src 'self'; media-src 'self' blob:"})

    async def studio_css(request: Request) -> Response:
        return Response(studio_files.get("studio.css", b""), media_type="text/css",
                        headers={"Cache-Control": "no-cache",
                                 "Content-Security-Policy": "default-src 'self'; media-src 'self' blob:"})

    app.router.routes.append(Route("/studio/studio.js", endpoint=studio_js, methods=["GET"]))
    app.router.routes.append(Route("/studio/studio.css", endpoint=studio_css, methods=["GET"]))
    app.router.routes.append(Route("/studio", endpoint=studio_html, methods=["GET"]))

    if config is not None:
        mount_admin(app, override_dir=ICONS_DIR)
    app.add_middleware(TokenMiddleware, tokens=tokens if base.admin_password.strip() else None)
    return app
