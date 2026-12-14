"""Service-specific failures. `EngineFailed` and `NotFound` come from `scuti_mimic`."""
from __future__ import annotations

from scuti_mimic.errors import MimicError


class IdentityRequired(MimicError):
    code = "identity_required"
    status = 401


class Busy(MimicError):
    code = "busy"
    status = 429


class TooLarge(MimicError):
    code = "too_large"
    status = 413
