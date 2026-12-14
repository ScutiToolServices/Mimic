"""Resolve the saved transcription and cloning slots without owning any synthesis logic."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

from scuti_mimic import Audio8Cloner, HttpCloner, HttpTranscriber, OpenAITranscriber, WhisperTranscriber
from scuti_tool_common.admin import Backends, ProbeError

from .config import Settings


SPEECH_SLOT = "speech"
TRANSCRIPTION_SLOT = "transcription"
TRANSCRIPTION_APIS = ("localrouter", "openai")
_ADDRESS_HINT = "http://127.0.0.1:29656"
_MODELS_DIR = Path("models")


async def probe_speech(url: str, token: str) -> str:
    """The admin page's Test button for the speech slot: reachable, then identify the active model."""
    try:
        async with asyncio.timeout(5):
            await HttpCloner(url, token=token).model()
    except TimeoutError:
        raise ProbeError("Could not reach that address.") from None
    except Exception:
        raise ProbeError("Could not identify the cloning model at that address.") from None
    return "Connected; found an active cloning model."


async def probe_transcription(url: str, token: str) -> str:
    """The admin page's Test button for the transcription slot: reachable, then identify the active model."""
    try:
        async with asyncio.timeout(5):
            await HttpTranscriber(url, token=token).model()
    except TimeoutError:
        raise ProbeError("Could not reach that address.") from None
    except Exception:
        raise ProbeError("Could not identify the transcription model at that address.") from None
    return "Connected; found an active transcription model."


class MimicSelection:
    """One Mimic per connector configuration, so the generation slot holds across calls.

    A slot with no address saved runs the built-in model (weights in the state folder's
    ``models/``); a saved address swaps in the HTTP connector. One ``Mimic`` per
    configuration, and the old one's GPU model is closed when replaced.
    """

    def __init__(
        self,
        settings: Settings,
        backends: Backends,
        mimic_factory: Callable[[], object] | None = None,
    ) -> None:
        self._settings = settings
        self._backends = backends
        self._models_dir: Path = settings.state_dir / "models"
        self._injected = mimic_factory() if mimic_factory else None
        self._lock = asyncio.Lock()
        self._current_mimic: tuple[tuple, object] | None = None

    def _make_mimic(self, speech_remote, transcription_remote, limits, provider=("localrouter", "")):
        max_bytes, max_chars, max_voices, timeout_s = limits
        cloner = None
        if speech_remote is not None:
            url, token = speech_remote
            cloner = HttpCloner(url, token=token, timeout_s=timeout_s)
        else:
            cloner = Audio8Cloner(str(self._models_dir / "audio8"))
        transcriber = None
        if transcription_remote is not None:
            url, token = transcription_remote
            api, model = provider
            transcriber = (OpenAITranscriber(model, token, url) if api == "openai"
                           else HttpTranscriber(url, token=token))
        else:
            transcriber = WhisperTranscriber(str(self._models_dir / "whisper"))
        from scuti_mimic import Mimic

        return Mimic(
            cloner=cloner,
            transcriber=transcriber,
            models_dir=str(self._models_dir),
            voices_dir=str(self._settings.data_dir / "voices"),
            ffmpeg=self._settings.ffmpeg,
            max_bytes=max_bytes,
            max_chars=max_chars,
            max_voices=max_voices,
            timeout_s=timeout_s,
        )

    async def current(self) -> tuple[object, bool, bool]:
        """Return the Mimic and whether each of its two slots is remote."""
        if self._injected is not None:
            return self._injected, False, False
        async with self._lock:
            speech_remote, transcription_remote = await self._backends.call(self._addresses)
            limits = await asyncio.to_thread(self._limits)
            provider = await self._backends.call(self._backends.provider, TRANSCRIPTION_SLOT)
            config_key = (speech_remote, transcription_remote, limits, provider)
            if self._current_mimic is None or self._current_mimic[0] != config_key:
                await self._close_current()
                self._current_mimic = (config_key, self._make_mimic(speech_remote, transcription_remote, limits, provider))
            return self._current_mimic[1], speech_remote is not None, transcription_remote is not None

    def _addresses(self):
        return self._backends.get(SPEECH_SLOT), self._backends.get(TRANSCRIPTION_SLOT)

    def _limits(self):
        settings = self._settings
        return settings.max_bytes, settings.max_chars, settings.max_voices, settings.timeout_s

    async def _close_current(self) -> None:
        if self._current_mimic is not None:
            close = getattr(self._current_mimic[1], "close", None)
            if close is not None:
                await close()
            self._current_mimic = None

    async def close(self) -> None:
        """Free the current Mimic's GPU model on shutdown."""
        async with self._lock:
            if self._injected is not None:
                close = getattr(self._injected, "close", None)
                if close is not None:
                    await close()
            await self._close_current()
