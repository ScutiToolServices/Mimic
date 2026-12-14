"""scuti_mimic: voice impersonation as a library.

Consent-based voice cloning and reading checks. The package never imports the
service, a web server, or (at import time) torch or faster-whisper.

Public names: :class:`Mimic`, :class:`Transcriber`, :class:`Cloner`,
:class:`WhisperTranscriber`, :class:`Audio8Cloner`, :class:`HttpTranscriber`,
:class:`HttpCloner`, :func:`download_whisper`, :func:`download_audio8`,
:class:`ImpersonatorStore`, the models, the errors, :func:`random_script`,
:func:`check_reading`.
"""

from .audio import to_mp3, to_wav
from .connectors import (
    Audio8Cloner,
    Cloner,
    HttpCloner,
    HttpTranscriber,
    OpenAITranscriber,
    Transcriber,
    WhisperTranscriber,
    download_audio8,
    download_whisper,
)
from .core import Mimic
from .errors import (
    AlreadyExists,
    EngineFailed,
    InvalidInput,
    MimicError,
    NotFound,
    QuotaExceeded,
)
from .models import Impersonator, ReadingCheck, Script, Speech
from .presets import preset_impersonators, preset_wav
from .reading import check_reading
from .scripts import random_script
from .store import ImpersonatorStore

__all__ = [
    "Mimic",
    "Transcriber",
    "Cloner",
    "WhisperTranscriber",
    "Audio8Cloner",
    "HttpTranscriber",
    "OpenAITranscriber",
    "HttpCloner",
    "download_whisper",
    "download_audio8",
    "ImpersonatorStore",
    "Impersonator",
    "ReadingCheck",
    "Script",
    "Speech",
    "AlreadyExists",
    "EngineFailed",
    "InvalidInput",
    "MimicError",
    "NotFound",
    "QuotaExceeded",
    "random_script",
    "check_reading",
    "to_wav",
    "to_mp3",
    "preset_impersonators",
    "preset_wav",
]
