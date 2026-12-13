"""Stable, coded failures. Messages are safe to show a user: no paths, no secrets."""


class MimicError(Exception):
    code = "mimic_error"


class InvalidInput(MimicError):
    code = "invalid_input"


class NotFound(MimicError):
    code = "not_found"


class AlreadyExists(MimicError):
    code = "already_exists"


class QuotaExceeded(MimicError):
    code = "quota_exceeded"


class EngineFailed(MimicError):
    code = "engine_failed"
