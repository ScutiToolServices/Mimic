"""Connectors: the built-in Whisper / Audio8 models and HTTP transcription / cloning services."""

from __future__ import annotations

import asyncio
import base64
import importlib.metadata
import json
import time
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from .errors import EngineFailed, InvalidInput

_MODELS_TTL_S = 30.0
_BAD_INPUT = (400, 413, 415, 422)
_MAX_MODEL_ID = 512
_MAX_REPLY_BYTES = 16 * 1024 * 1024


class Transcriber(Protocol):
    """A source of transcripts from WAV audio."""

    async def transcribe(self, wav: bytes) -> str:
        """Turn *wav* into a transcript string."""
        ...

    async def identity(self) -> str | None:
        """A stable name of the connector and model; None when it cannot be told."""
        ...

    async def ready(self) -> bool:
        """Whether the connector can transcribe right now. Never raises."""
        ...


class Cloner(Protocol):
    """A source of speech in someone's voice."""

    async def speak(self, text: str, reference: bytes, reference_text: str) -> bytes:
        """Speak *text* in the voice of *reference* (WAV), returning WAV bytes."""
        ...

    async def identity(self) -> str | None:
        """A stable name of the connector and model; None when it cannot be told."""
        ...

    async def ready(self) -> bool:
        """Whether the connector can speak right now. Never raises."""
        ...


async def download_whisper(folder: str | Path) -> None:
    """Pull the built-in Whisper weights into *folder* (off the event loop)."""
    try:
        import scuti_stt_whisper
    except ImportError as error:
        raise EngineFailed("Install scuti-mimic[builtin] to use the built-in transcription model.") from error
    try:
        await scuti_stt_whisper.download(folder)
    except Exception as error:
        raise EngineFailed("The built-in transcription model could not be downloaded. Try again.") from error


async def download_audio8(folder: str | Path) -> None:
    """Pull the built-in Audio8 weights into *folder* (off the event loop)."""
    try:
        import scuti_tts_audio8
    except ImportError as error:
        raise EngineFailed("Install scuti-mimic[builtin] to use the built-in voice-cloning model.") from error
    try:
        await scuti_tts_audio8.download(folder)
    except Exception as error:
        raise EngineFailed("The built-in voice-cloning model could not be downloaded. Try again.") from error


class _HttpBase:
    """Shared behaviour for the HTTP connectors."""

    def __init__(
        self,
        url: str,
        token: str = "",
        *,
        timeout_s: float = 110,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._url = url.rstrip("/")
        self._token = token
        self._timeout_s = timeout_s
        self._client = client
        self._model: str | None = None
        self._model_at = 0.0

    def _headers(self) -> dict[str, str]:
        headers = {"Accept-Encoding": "identity"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout_s, follow_redirects=False)

    async def model(self) -> str:
        """The id of the router's matching slot, kept for 30 s."""
        if self._model is not None and time.monotonic() - self._model_at < _MODELS_TTL_S:
            return self._model
        own = self._client is None
        http = self._client if self._client is not None else self._new_client()
        try:
            _, body = await self._request(http, "GET", "/v1/models")
            try:
                data = json.loads(body)["data"]
            except (ValueError, KeyError, TypeError) as error:
                raise EngineFailed("The model could not be read.") from error
            if not isinstance(data, list):
                raise EngineFailed("The model could not be read.")
            model: str | None = None
            for entry in data:
                if isinstance(entry, dict) and entry.get("slot") == self._slot:
                    candidate = entry.get("id")
                    model = candidate if isinstance(candidate, str) and 0 < len(candidate) <= _MAX_MODEL_ID else None
                    break
            if model is None:
                raise EngineFailed("The model could not be read.")
            self._model = model
            self._model_at = time.monotonic()
            return model
        finally:
            if own:
                await http.aclose()

    async def _request(
        self,
        http: httpx.AsyncClient,
        method: str,
        path: str,
        *,
        data: dict | None = None,
        files: dict | None = None,
        json: dict | None = None,
    ) -> tuple[int, bytes]:
        """Bounded reply; status in _BAD_INPUT becomes InvalidInput, anything else EngineFailed."""
        try:
            async with asyncio.timeout(self._timeout_s), http.stream(
                method, self._url + path, headers=self._headers(), follow_redirects=False, timeout=self._timeout_s,
                data=data, files=files, json=json,
            ) as reply:
                if reply.status_code in _BAD_INPUT:
                    raise InvalidInput("The service rejected that input.")
                if not 200 <= reply.status_code < 300:
                    raise EngineFailed("The service could not reach the model.")
                if reply.is_stream_consumed:
                    body = reply.content
                    if len(body) > _MAX_REPLY_BYTES:
                        raise EngineFailed("The service reply is too large.")
                else:
                    body = bytearray()
                    async for chunk in reply.aiter_raw():
                        if len(body) + len(chunk) > _MAX_REPLY_BYTES:
                            raise EngineFailed("The service reply is too large.")
                        body.extend(chunk)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, TimeoutError) as error:
            raise EngineFailed("The service could not be reached.") from error
        return reply.status_code, bytes(body)

    async def identity(self) -> str | None:
        try:
            model = await self.model()
        except Exception:
            return None
        return f"http:{self._url}:{model}"

    async def ready(self) -> bool:
        try:
            await self.model()
            return True
        except Exception:
            return False


class HttpTranscriber(_HttpBase):
    """An OpenAI-compatible transcription service at *url*."""

    _slot = "transcription"

    def __init__(
        self,
        url: str,
        token: str = "",
        *,
        timeout_s: float = 110,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(url, token, timeout_s=timeout_s, client=client)

    def _fields(self) -> dict:
        return {"response_format": "json"}

    async def transcribe(self, wav: bytes) -> str:
        """POST *wav* as multipart ``file`` to ``{url}/v1/audio/transcriptions``."""
        own = self._client is None
        http = self._client if self._client is not None else self._new_client()
        try:
            _, body = await self._request(
                http,
                "POST",
                "/v1/audio/transcriptions",
                data=self._fields(),
                files={"file": ("audio.wav", wav, "audio/wav")},
            )
        finally:
            if own:
                await http.aclose()
        if not isinstance(body, bytes):
            raise EngineFailed("The transcription service sent an unreadable reply.")
        try:
            data = body.decode("utf-8")
        except UnicodeError as error:
            raise EngineFailed("The transcription service sent an unreadable reply.") from error
        try:
            parsed = json.loads(data)
        except ValueError as error:
            raise EngineFailed("The transcription service sent an unreadable reply.") from error
        if not isinstance(parsed, dict):
            raise EngineFailed("The transcription service sent an unreadable reply.")
        text = parsed.get("text")
        if not isinstance(text, str):
            raise EngineFailed("The transcription service sent an unreadable reply.")
        return text


class OpenAITranscriber(HttpTranscriber):
    """Transcription by OpenAI with the model you name."""

    def __init__(
        self,
        model: str,
        token: str,
        url: str = "",
        *,
        timeout_s: float = 110,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(url or "https://api.openai.com", token, timeout_s=timeout_s, client=client)
        self._name = model

    def _fields(self) -> dict:
        return {"model": self._name, "response_format": "json"}

    async def model(self) -> str:
        """The configured model, checked with OpenAI at most every 30 s."""
        if self._model is None or time.monotonic() - self._model_at >= _MODELS_TTL_S:
            own = self._client is None
            http = self._client if self._client is not None else self._new_client()
            try:
                await self._request(http, "GET", f"/v1/models/{quote(self._name, safe='')}")
            except InvalidInput as error:
                raise EngineFailed("The model could not be read.") from error
            finally:
                if own:
                    await http.aclose()
            self._model, self._model_at = self._name, time.monotonic()
        return self._name


class HttpCloner(_HttpBase):
    """An HTTP voice-cloning service at *url*."""

    _slot = "speech"

    def __init__(
        self,
        url: str,
        token: str = "",
        *,
        timeout_s: float = 1800,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(url, token, timeout_s=timeout_s, client=client)

    async def speak(self, text: str, reference: bytes, reference_text: str) -> bytes:
        """POST JSON to ``{url}/v1/audio/speech``; reply is WAV bytes."""
        own = self._client is None
        http = self._client if self._client is not None else self._new_client()
        try:
            _, body = await self._request(
                http,
                "POST",
                "/v1/audio/speech",
                json={
                    "input": text,
                    "reference_audio_base64": base64.b64encode(reference).decode("ascii"),
                    "reference_text": reference_text,
                    "response_format": "wav",
                },
            )
        finally:
            if own:
                await http.aclose()
        if not isinstance(body, bytes):
            raise EngineFailed("The cloning service sent an unreadable reply.")
        if body[:4] != b"RIFF" or body[8:12] != b"WAVE":
            raise EngineFailed("The cloning service did not return WAV audio.")
        return body


class WhisperTranscriber:
    """The built-in Whisper model: weights in *folder*, loaded once on first use.

    It never downloads by itself; call :func:`download_whisper` first when the
    weights are missing. A failed load may be retried on the next use.
    """

    def __init__(self, folder: str | Path) -> None:
        self._folder = Path(folder)
        self._lock = asyncio.Lock()
        self._model: Any = None

    async def _load(self) -> Any:
        if self._model is not None:
            return self._model
        async with self._lock:
            if self._model is not None:
                return self._model
            try:
                import scuti_stt_whisper
            except ImportError as error:
                raise EngineFailed(
                    "Install scuti-mimic[builtin] to use the built-in transcription model."
                ) from error
            if not await asyncio.to_thread(self._downloaded):
                raise EngineFailed(
                    "The built-in transcription model weights are missing. Download the model first."
                )
            try:
                self._model = await scuti_stt_whisper.Whisper.load(
                    self._folder, build="int8", english_only=True
                )
            except Exception as error:
                # Keep the failure unremembered so the next use retries the load.
                raise EngineFailed("The built-in transcription model could not be loaded. Try again.") from error
            return self._model

    async def transcribe(self, wav: bytes) -> str:
        model = await self._load()
        try:
            transcript = await model.transcribe(wav)
        except Exception as error:
            raise EngineFailed("The built-in transcription model could not transcribe that audio.") from error
        return transcript.text

    async def identity(self) -> str | None:
        version = None
        for dist in ("scuti-stt-whisper", "scuti_stt_whisper"):
            try:
                version = await asyncio.to_thread(importlib.metadata.version, dist)
                if version:
                    break
            except Exception:
                continue
        if version:
            return f"whisper:{version}:int8"
        return "whisper"

    async def ready(self) -> bool:
        try:
            import scuti_stt_whisper  # noqa: F401
            return await asyncio.to_thread(self._downloaded)
        except Exception:
            return False

    def _downloaded(self) -> bool:
        names = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
        return all((self._folder / name).is_file() for name in names)

    async def download(self) -> None:
        """Pull the weights this connector reads from; safe while the model is loaded."""
        await download_whisper(self._folder)


class Audio8Cloner:
    """The built-in Audio8 model: weights in *folder*, loaded once on first use.

    It never downloads by itself; call :func:`download_audio8` first when the
    weights are missing. A failed load may be retried on the next use.
    """

    def __init__(self, folder: str | Path) -> None:
        self._folder = Path(folder)
        self._lock = asyncio.Lock()
        self._model: Any = None
        self._inference: asyncio.Task[bytes] | None = None
        self._closed = False

    async def _load(self) -> Any:
        # Only the tracked inference task calls this method. Its caller holds
        # the lock, and future callers wait for it even if the caller cancels.
        if self._model is not None:
            return self._model
        try:
            import scuti_tts_audio8
        except ImportError as error:
            raise EngineFailed(
                "Install scuti-mimic[builtin] to use the built-in voice-cloning model."
            ) from error
        if not await asyncio.to_thread(self._downloaded):
            raise EngineFailed("The built-in voice-cloning model weights are missing. Download the model first.")
        try:
            self._model = await scuti_tts_audio8.Audio8.load(self._folder, build="bfloat16")
        except RuntimeError as error:
            if str(error) == "Audio8 needs an NVIDIA GPU":
                raise EngineFailed("The built-in voice-cloning model needs an NVIDIA GPU.") from error
            raise EngineFailed("The built-in voice-cloning model could not be loaded. Try again.") from error
        except Exception as error:
            raise EngineFailed("The built-in voice-cloning model could not be loaded. Try again.") from error
        return self._model

    async def speak(self, text: str, reference: bytes, reference_text: str) -> bytes:
        async with self._lock:
            if self._closed:
                raise EngineFailed("The voice-cloning engine has closed. Try again.")
            if self._inference is not None and not self._inference.done():
                await asyncio.wait({self._inference})
            task = self._inference = asyncio.create_task(self._speak(text, reference, reference_text))
            task.add_done_callback(self._inference_finished)
            return await asyncio.shield(task)

    def _inference_finished(self, task: asyncio.Task[bytes]) -> None:
        if not task.cancelled():
            task.exception()
        if self._inference is task:
            self._inference = None

    async def _speak(self, text: str, reference: bytes, reference_text: str) -> bytes:
        model = await self._load()
        try:
            return await model.synthesize(text, reference=reference, reference_text=reference_text)
        except Exception as error:
            raise EngineFailed("The built-in voice-cloning model could not synthesize that input.") from error

    async def identity(self) -> str | None:
        try:
            import scuti_tts_audio8
        except ImportError:
            return None
        version = None
        for dist in ("scuti-tts-audio8", "scuti_tts_audio8"):
            try:
                version = await asyncio.to_thread(importlib.metadata.version, dist)
                if version:
                    break
            except Exception:
                continue
        if version:
            return f"audio8:{version}:bfloat16"
        return "audio8"

    async def ready(self) -> bool:
        try:
            return not self._closed and await asyncio.to_thread(self._can_run)
        except Exception:
            return False

    def _can_run(self) -> bool:
        import scuti_tts_audio8  # noqa: F401

        if not self._downloaded():
            return False
        import torch

        return torch.cuda.is_available()

    def _downloaded(self) -> bool:
        return all(
            (self._folder / name).is_file()
            for name in (
                "config.json",
                "generation_config.json",
                "tokenizer.json",
                "tokenizer_config.json",
                "special_tokens_map.json",
                "preprocessor_config.json",
                "processor_config.json",
                "model.safetensors",
                "codec.pth",
                "modeling_arktts.py",
                "modeling_arktts_codec.py",
                "configuration_arktts.py",
                "processing_arktts.py",
            )
        )

    async def download(self) -> None:
        """Pull the weights this connector reads from; safe while the model is loaded."""
        await download_audio8(self._folder)

    async def unload(self) -> None:
        """Drop the model and free GPU memory. Calls after this raise EngineFailed."""
        async with self._lock:
            self._closed = True
            if self._inference is not None:
                await asyncio.wait({self._inference})
            if self._model is not None:
                await self._model.unload()
                self._model = None
