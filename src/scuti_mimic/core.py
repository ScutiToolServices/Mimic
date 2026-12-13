"""The Mimic: voice impersonation through one cloner and one transcriber."""

from __future__ import annotations

import asyncio
import io
import wave
from pathlib import Path

from .audio import to_wav
from .text import prepare
from .reading import check_reading
from .connectors import (
    Audio8Cloner,
    Cloner,
    HttpCloner,
    HttpTranscriber,
    Transcriber,
    WhisperTranscriber,
)
from .errors import (
    AlreadyExists,
    EngineFailed,
    InvalidInput,
    NotFound,
    QuotaExceeded,
)
from .models import Impersonator, ReadingCheck, Script, Speech
from .presets import preset_impersonators, preset_wav
from .scripts import random_script
from .store import ImpersonatorStore

_MAX_CONVERT_SECONDS = 90
_MAX_TRANSCRIPT_CHARS = 2000


class Mimic:
    """Create and speak with impersonators through a cloner and a transcriber.

    Store and file work runs in worker threads. Blocking calls never touch the
    event loop. One generation runs at a time per instance when ``max_concurrent``
    is 1.
    """

    def __init__(
        self,
        cloner: Cloner | None = None,
        transcriber: Transcriber | None = None,
        *,
        models_dir="models",
        voices_dir="voices",
        ffmpeg="ffmpeg",
        max_bytes=20 * 1024 * 1024,
        max_chars=5000,
        max_voices=50,
        timeout_s=1800,
        max_concurrent=1,
    ) -> None:
        self._cloner = cloner if cloner is not None else Audio8Cloner(Path(models_dir) / "audio8")
        self._transcriber = transcriber if transcriber is not None else WhisperTranscriber(Path(models_dir) / "whisper")
        self._ffmpeg = ffmpeg
        self._max_bytes = max_bytes
        self._max_chars = max_chars
        self._timeout_s = timeout_s
        self._store = ImpersonatorStore(voices_dir, max_per_owner=max_voices)
        self._slots = asyncio.Semaphore(max_concurrent)

    def random_script(self, seconds: float = 15) -> Script:
        """A reading script whose spoken length is near *seconds* (10 to 30 s)."""
        return random_script(seconds)

    async def check_reading(self, script: str, audio: bytes) -> ReadingCheck:
        """Compare *audio* (up to 90 s) with *script* and return a :class:`ReadingCheck`."""
        if len(script) > self._max_chars:
            raise InvalidInput("The reading script is too long.")
        if len(audio) > self._max_bytes:
            raise InvalidInput("The recording is too large.")
        wav, _ = await to_wav(audio, ffmpeg=self._ffmpeg, max_seconds=_MAX_CONVERT_SECONDS)
        transcript = await self._transcriber.transcribe(wav)
        if len(transcript) > self._max_chars:
            raise InvalidInput("The recognized text is too long to check.")
        return await asyncio.to_thread(check_reading, script, transcript)

    async def transcribe(self, audio: bytes) -> str:
        """Transcribe *audio* (up to 90 s) into a string."""
        if len(audio) > self._max_bytes:
            raise InvalidInput("The recording is too large.")
        wav, _ = await to_wav(audio, ffmpeg=self._ffmpeg, max_seconds=_MAX_CONVERT_SECONDS)
        return await self._transcriber.transcribe(wav)

    async def create(
        self,
        owner: str,
        name: str,
        audio: bytes,
        *,
        consent: bool,
        transcript: str | None = None,
    ) -> Impersonator:
        """Store *audio* as *name* for *owner*.

        ``consent`` must be exactly ``True``. The recording must last 5 to 30 s after
        conversion. A missing or blank *transcript* is drafted with the transcriber
        (empty result: ``InvalidInput``); it is capped at 2000 characters.
        """
        if not isinstance(owner, str) or not owner.strip():
            raise InvalidInput("The owner must be a non-blank string.")
        if consent is not True:
            raise InvalidInput("Consent must be given before a voice can be copied.")
        if len(audio) > self._max_bytes:
            raise InvalidInput("The recording is too large.")
        wav, duration = await to_wav(audio, ffmpeg=self._ffmpeg, max_seconds=30)
        if not 5 <= duration <= 30:
            raise InvalidInput("The recording must last 5 to 30 seconds.")
        if transcript is None or not str(transcript).strip():
            transcript = await self._transcriber.transcribe(wav)
        transcript = str(transcript).strip()
        if not transcript:
            raise InvalidInput("No speakable text was found in the recording.")
        if len(transcript) > _MAX_TRANSCRIPT_CHARS:
            raise InvalidInput(f"The transcript is {len(transcript)} characters; the limit is {_MAX_TRANSCRIPT_CHARS}.")
        return await asyncio.to_thread(self._store.add, owner, name, wav, transcript, duration)

    async def impersonators(self, owner: str) -> list[Impersonator]:
        """Built-in presets first, then this owner's voices, newest first."""
        if not isinstance(owner, str) or not owner.strip():
            raise InvalidInput("The owner must be a non-blank string.")
        preset_voices = await asyncio.to_thread(preset_impersonators)
        owned = await asyncio.to_thread(self._store.list, owner)
        return [*preset_voices, *owned]

    async def delete(self, owner: str, name: str) -> None:
        """Delete *name* for *owner*. Presets refuse with ``InvalidInput``."""
        if not isinstance(owner, str) or not owner.strip():
            raise InvalidInput("The owner must be a non-blank string.")
        if name.lower() in {"marigold", "beatrix", "tobias", "rowan"}:
            raise InvalidInput("A built-in character cannot be deleted.")
        await asyncio.to_thread(self._store.delete, owner, name)

    async def speak(self, owner: str, text: str, impersonator: str) -> Speech:
        """Speak *text* in *impersonator*'s voice for *owner*."""
        if not isinstance(owner, str) or not owner.strip():
            raise InvalidInput("The owner must be a non-blank string.")
        prepared = await asyncio.to_thread(prepare, text, self._max_chars)
        if impersonator.lower() in {"marigold", "beatrix", "tobias", "rowan"}:
            reference = await asyncio.to_thread(preset_wav, impersonator)
            if reference is None:
                raise InvalidInput("That built-in character is not offered.")
            preset_voices = await asyncio.to_thread(preset_impersonators)
            chosen = next((v for v in preset_voices if v.name.lower() == impersonator.lower()), None)
            if chosen is None:
                raise InvalidInput("That built-in character is not offered.")
            reference_text = chosen.transcript
        else:
            impersonator_obj, reference = await asyncio.to_thread(self._store.get, owner, impersonator)
            reference_text = impersonator_obj.transcript
        try:
            async with asyncio.timeout(self._timeout_s):
                async with self._slots:
                    wav = await self._cloner.speak(prepared, reference, reference_text)
        except TimeoutError as error:
            raise EngineFailed("Voice generation took too long. Try again.") from error
        try:
            with wave.open(io.BytesIO(wav), "rb") as audio:
                duration = audio.getnframes() / audio.getframerate()
        except (EOFError, wave.Error) as error:
            raise EngineFailed("The voice-cloning model returned invalid WAV audio.") from error
        return Speech(wav=wav, duration_s=duration)

    async def identity(self) -> str | None:
        """Who is cloning: the cloner and its model."""
        return await self._cloner.identity()

    async def ready(self) -> bool:
        """Whether both connectors can work right now. Never raises."""
        try:
            return await self._cloner.ready() and await self._transcriber.ready()
        except Exception:
            return False

    async def download(self) -> None:
        """Pull every built-in model's weights; ``EngineFailed`` when there is nothing to pull."""
        pulls = []
        for connector in (self._cloner, self._transcriber):
            pull = getattr(connector, "download", None)
            if pull is not None:
                pulls.append(pull())
        if not pulls:
            raise EngineFailed("This connection has nothing to download.")
        await asyncio.gather(*pulls)

    async def close(self) -> None:
        """Free the cloner's GPU model."""
        unload = getattr(self._cloner, "unload", None)
        if unload is not None:
            await unload()


