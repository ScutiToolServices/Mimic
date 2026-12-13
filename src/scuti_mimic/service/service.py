"""Per-request orchestration around the Mimic package: voice cloning, speech generation, reading checks."""
from __future__ import annotations

import asyncio
import base64
import time

from scuti_mimic import (
    AlreadyExists,
    EngineFailed,
    Impersonator,
    InvalidInput,
    Mimic,
    NotFound,
    QuotaExceeded,
    Speech,
)
from scuti_mimic.audio import to_mp3

from .backend import MimicSelection
from .config import Settings
from .contract import (
    CheckOut,
    CloneResult,
    DeleteResult,
    SpeakResult,
    TranscribeOut,
    VoiceInfo,
    VoiceList,
)
from .errors import Busy, IdentityRequired, TooLarge
from .store import AudioStore, StoredAudio


class MimicService:
    def __init__(
        self,
        settings: Settings,
        selection: MimicSelection,
        store: AudioStore,
    ) -> None:
        self._settings = settings
        self._selection = selection
        self._store = store
        self._active = 0
        self._max_jobs = settings.max_jobs

    # ---- capacity ---------------------------------------------------------

    def _check_capacity(self) -> None:
        if self._active >= self._max_jobs:
            raise Busy("Mimic is busy. Try again shortly.")
        self._active += 1

    def _release(self) -> None:
        self._active = max(0, self._active - 1)

    # ---- owner validation ------------------------------------------------

    @staticmethod
    def _owner(owner: str) -> str:
        if not isinstance(owner, str) or not owner.strip():
            raise IdentityRequired("Send X-Requester-Username.")
        return owner.strip()

    # ---- audio helpers ----------------------------------------------------

    @staticmethod
    def _decode_audio(raw: str, max_bytes: int) -> bytes:
        if len(raw) > 4 * ((max_bytes + 2) // 3):
            raise TooLarge("The recording is too large.")
        try:
            data = base64.b64decode(raw, validate=True)
        except Exception:
            raise InvalidInput("audio must be base64-encoded bytes.") from None
        if len(data) > max_bytes:
            raise TooLarge("The recording is too large.")
        return data

    # ---- API methods ------------------------------------------------------

    async def script(self, seconds: float = 15) -> dict:
        """Generate a random reading script."""
        mimic, _, _ = await self._selection.current()
        try:
            result = mimic.random_script(seconds)
        except ValueError:
            raise InvalidInput("Script length must be between 10 and 30 seconds.") from None
        return {"text": result.text, "estimated_seconds": result.estimated_seconds}

    async def transcribe(self, owner: str, audio_b64: str) -> TranscribeOut:
        """Transcribe recording audio to text."""
        owner = self._owner(owner)
        self._check_capacity()
        try:
            max_bytes = await asyncio.to_thread(lambda: self._settings.max_bytes)
            audio = await asyncio.to_thread(self._decode_audio, audio_b64, max_bytes)
            mimic, _, _ = await self._selection.current()
            text = await mimic.transcribe(audio)
            if not text:
                raise InvalidInput("No speakable text was found in the recording.")
            return TranscribeOut(text=text, message="Recording transcribed.")
        finally:
            self._release()

    async def check_reading(self, owner: str, script: str, audio_b64: str) -> CheckOut:
        """Compare recording audio against a script and return progress."""
        owner = self._owner(owner)
        self._check_capacity()
        try:
            max_bytes = await asyncio.to_thread(lambda: self._settings.max_bytes)
            audio = await asyncio.to_thread(self._decode_audio, audio_b64, max_bytes)
            mimic, _, _ = await self._selection.current()
            result = await mimic.check_reading(script, audio)
            done_msg = "Finished reading." if result.done else "Keep reading."
            return CheckOut(heard=result.heard, progress=result.progress, done=result.done, message=done_msg)
        finally:
            self._release()

    async def voices(self, owner: str) -> VoiceList:
        """List the requester's voices, presets first."""
        owner = self._owner(owner)
        mimic, _, _ = await self._selection.current()
        impersonators = await mimic.impersonators(owner)
        return VoiceList(
            voices=[
                VoiceInfo(
                    name=v.name,
                    preset=v.preset,
                    description=v.description,
                    duration_s=v.duration_s,
                    created_at=v.created_at,
                )
                for v in impersonators
            ],
            message=f"{len(impersonators)} voice(s) available to you.",
        )

    async def create_voice(
        self,
        owner: str,
        name: str,
        audio_b64: str,
        consent: bool,
        transcript: str | None = None,
    ) -> CloneResult:
        """Store a consented cloned voice."""
        owner = self._owner(owner)
        if consent is not True:
            raise InvalidInput("Consent must be given before a voice can be copied.")
        self._check_capacity()
        try:
            max_bytes = await asyncio.to_thread(lambda: self._settings.max_bytes)
            audio = await asyncio.to_thread(self._decode_audio, audio_b64, max_bytes)
            mimic, _, _ = await self._selection.current()
            impersonator = await mimic.create(owner, name, audio, consent=consent, transcript=transcript)
            return CloneResult(
                name=impersonator.name,
                transcript=impersonator.transcript,
                duration_s=impersonator.duration_s,
                message="Consented synthetic voice stored.",
            )
        finally:
            self._release()

    async def delete_voice(self, owner: str, name: str) -> DeleteResult:
        """Delete a consented cloned voice."""
        owner = self._owner(owner)
        mimic, _, _ = await self._selection.current()
        await mimic.delete(owner, name)
        return DeleteResult(name=name, message="Consented cloned voice deleted.")

    async def speak(self, owner: str, text: str, voice: str) -> SpeakResult:
        """Speak text in the given voice and store the MP3 result."""
        owner = self._owner(owner)
        self._check_capacity()
        try:
            mimic, _, _ = await self._selection.current()
            speech = await mimic.speak(owner, text, voice)
            mp3 = await to_mp3(speech.wav, ffmpeg=self._settings.ffmpeg)
            file_id = AudioStore.file_id()
            stored = await asyncio.to_thread(
                self._store.put, owner, file_id, mp3, speech.duration_s
            )
            return SpeakResult(
                file_id=file_id,
                voice=voice,
                duration_s=stored.duration_s,
                size_bytes=stored.size_bytes,
                message=f"Synthetic speech ready ({stored.duration_s:.1f} s).",
            )
        finally:
            self._release()

    async def get_audio(self, owner: str, file_id: str) -> StoredAudio | None:
        """Retrieve a stored MP3; None when unknown, expired, or not owned."""
        owner = self._owner(owner)
        return await asyncio.to_thread(self._store.get, owner, file_id)

    # ---- admin helpers ----------------------------------------------------

    async def ready(self) -> bool:
        """Whether both connectors are ready. Never raises."""
        mimic, _, _ = await self._selection.current()
        return await mimic.ready()

    async def download(self) -> None:
        """Pull built-in model weights (used by the admin Download button)."""
        selection = self._selection
        # Use a dedicated Mimic instance for download so we don't interfere with the live one
        from scuti_mimic import Audio8Cloner, WhisperTranscriber

        models_dir = selection._models_dir
        cloner = Audio8Cloner(str(models_dir / "audio8"))
        transcriber = WhisperTranscriber(str(models_dir / "whisper"))
        mimic = Mimic(cloner=cloner, transcriber=transcriber, models_dir=str(models_dir))
        await mimic.download()
