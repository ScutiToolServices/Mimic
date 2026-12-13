"""Frozen result models for voice cloning and reading checks."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Script:
    """A reading script and the time it takes to speak it at a normal pace."""

    text: str
    estimated_seconds: float


@dataclass(frozen=True)
class ReadingCheck:
    """The result of comparing a spoken transcript with a script."""

    heard: str
    progress: float
    done: bool


@dataclass(frozen=True)
class Impersonator:
    """One voice a user can imitate: a built-in character or a cloned reference."""

    name: str
    preset: bool
    description: str
    transcript: str
    duration_s: float
    created_at: float | None


@dataclass(frozen=True)
class Speech:
    """Generated speech as WAV bytes with its duration in seconds."""

    wav: bytes
    duration_s: float
