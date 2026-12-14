"""Tool result models. `message` comes last: ember's generic formatter shows it first."""
from __future__ import annotations

from pydantic import BaseModel


class TranscribeOut(BaseModel):
    text: str
    message: str


class CheckOut(BaseModel):
    heard: str
    progress: float
    done: bool
    message: str


class VoiceInfo(BaseModel):
    name: str
    preset: bool
    description: str
    duration_s: float
    created_at: float | None = None


class VoiceList(BaseModel):
    voices: list[VoiceInfo]
    message: str


class CloneResult(BaseModel):
    name: str
    transcript: str
    duration_s: float
    message: str


class DeleteResult(BaseModel):
    name: str
    message: str


class SpeakResult(BaseModel):
    file_id: str
    voice: str
    duration_s: float
    size_bytes: int
    message: str
