"""Per-owner impersonator records: a JSON sidecar plus the reference WAV.

Blocking by design (plain file IO); the service calls it through asyncio.to_thread.
Names are hashed for portable file paths.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from .errors import AlreadyExists, InvalidInput, NotFound
from .models import Impersonator

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,19}\Z")

_LOCK = Lock()


@dataclass(frozen=True)
class _Record:
    name: str
    preset: bool
    description: str
    transcript: str
    duration_s: float
    created_at: float | None


class ImpersonatorStore:
    """One folder per owner (SHA-256), one JSON sidecar plus one WAV per voice."""

    def __init__(self, folder: str | Path, *, max_per_owner: int = 50) -> None:
        self._root = Path(folder)
        self._max_per_owner = max_per_owner

    def _owner_dir(self, owner: str) -> Path:
        return self._root / hashlib.sha256(owner.encode("utf-8")).hexdigest()

    @staticmethod
    def _key(name: str) -> str:
        """Hash names for Windows reserved names, trailing dots and case sensitivity."""
        return hashlib.sha256(name.encode("utf-8")).hexdigest()

    def _validate(self, name: str, *, allow_preset: bool = False) -> None:
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise InvalidInput(
                "Voice name must be 1–20 ASCII letters, digits, dots, underscores or hyphens; start with a letter or digit."
            )
        if not allow_preset and name.lower() in {"marigold", "beatrix", "tobias", "rowan"}:
            raise InvalidInput("That name is reserved for a built-in character.")

    def _read_record(self, owner_dir: Path, key: str) -> _Record | None:
        try:
            data = json.loads((owner_dir / f"{key}.json").read_text("utf-8"))
        except (OSError, ValueError):
            return None
        try:
            if data.get("consent") is not True or data.get("state") != "active":
                return None
            return _Record(
                name=data["name"],
                preset=bool(data.get("preset", False)),
                description=str(data.get("description", "")),
                transcript=str(data["transcript"]),
                duration_s=float(data["duration_s"]),
                created_at=float(data["created_at"]) if data.get("created_at") is not None else None,
            )
        except (KeyError, TypeError, ValueError):
            return None

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    def add(
        self,
        owner: str,
        name: str,
        wav: bytes,
        transcript: str,
        duration_s: float,
    ) -> Impersonator:
        """Save *wav* and *transcript* as *name* for *owner*. Blocking."""
        with _LOCK:
            self._validate(name)
            owner_dir = self._owner_dir(owner)
            owner_dir.mkdir(parents=True, exist_ok=True)
            try:
                owner_dir.chmod(0o700)
            except OSError:
                pass
            key = self._key(name)
            if (owner_dir / f"{key}.json").exists():
                raise AlreadyExists("A voice with that name already exists.")
            count = sum(1 for p in owner_dir.glob("*.json") if p.stem != key)
            if count >= self._max_per_owner:
                from .errors import QuotaExceeded

                raise QuotaExceeded("You have stored the maximum number of voices.")
            record = {
                "name": name,
                "preset": False,
                "consent": True,
                "state": "active",
                "description": "",
                "transcript": transcript,
                "duration_s": duration_s,
                "created_at": time.time(),
            }
            self._write(owner_dir / f"{key}.wav", wav)
            self._write(owner_dir / f"{key}.json", json.dumps(record).encode("utf-8"))
            return Impersonator(
                name=name,
                preset=False,
                description="",
                transcript=transcript,
                duration_s=duration_s,
                created_at=record["created_at"],
            )

    def list(self, owner: str) -> list[Impersonator]:
        """Active impersonators for *owner*, newest first."""
        with _LOCK:
            owner_dir = self._owner_dir(owner)
            if not owner_dir.exists():
                return []
            rows: list[_Record] = []
            for path in owner_dir.glob("*.json"):
                key = path.stem
                record = self._read_record(owner_dir, key)
                if record is not None:
                    rows.append(record)
            rows.sort(key=lambda r: r.created_at or 0.0, reverse=True)
            return [
                Impersonator(
                    name=r.name,
                    preset=r.preset,
                    description=r.description,
                    transcript=r.transcript,
                    duration_s=r.duration_s,
                    created_at=r.created_at,
                )
                for r in rows
            ]

    def get(self, owner: str, name: str) -> tuple[Impersonator, bytes]:
        """Return ``(impersonator, wav)`` for *name*, or ``NotFound``."""
        with _LOCK:
            self._validate(name)
            owner_dir = self._owner_dir(owner)
            key = self._key(name)
            record = self._read_record(owner_dir, key)
            if record is None:
                raise NotFound("That voice is not stored.")
            wav_path = owner_dir / f"{key}.wav"
            try:
                wav = wav_path.read_bytes()
            except OSError as error:
                raise NotFound("That voice is not stored.") from error
            return (
                Impersonator(
                    name=record.name,
                    preset=record.preset,
                    description=record.description,
                    transcript=record.transcript,
                    duration_s=record.duration_s,
                    created_at=record.created_at,
                ),
                wav,
            )

    def delete(self, owner: str, name: str) -> None:
        """Remove *name* for *owner*, or ``NotFound``."""
        with _LOCK:
            self._validate(name)
            owner_dir = self._owner_dir(owner)
            key = self._key(name)
            wav = owner_dir / f"{key}.wav"
            json_path = owner_dir / f"{key}.json"
            removed = False
            for path in (wav, json_path):
                try:
                    path.unlink()
                    removed = True
                except FileNotFoundError:
                    pass
            if not removed:
                raise NotFound("That voice is not stored.")
