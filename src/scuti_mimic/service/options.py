"""The Mimic options the admin page can change. The default shown is the value at start (.env or built in), which
load_settings already read; a saved value wins over it."""
from __future__ import annotations

from .config import Settings
from scuti_tool_common.runtime import Config, LiveSettings, Setting

MB = 1024 * 1024

# attribute of Settings -> (setting key, conversion to the attribute's unit)
FIELDS = {
    "max_bytes": ("max_upload_mb", lambda mb: int(mb * MB)),
    "max_chars": ("max_chars", int),
    "timeout_s": ("timeout_s", int),
    "ttl_hours": ("ttl_hours", int),
    "quota_bytes": ("quota_mb", lambda mb: mb * MB),
    "max_voices": ("max_voices", int),
    "max_jobs": ("max_jobs", int),
}


def schema(base: Settings) -> list[Setting]:
    return [
        Setting("max_upload_mb", "Largest upload (MB)", "float", base.max_bytes / MB, minimum=0.1, maximum=1024),
        Setting("max_chars", "Most transcript characters", "int", base.max_chars, minimum=1, maximum=100000),
        Setting("timeout_s", "Job time limit (seconds)", "int", base.timeout_s, minimum=1, maximum=7200),
        Setting("ttl_hours", "Keep generated audio for (hours)", "int", base.ttl_hours, minimum=1, maximum=8760),
        Setting("quota_mb", "Generated audio per user (MB)", "int", base.quota_bytes // MB, minimum=1, maximum=100000),
        Setting("max_voices", "Most voices per user", "int", base.max_voices, minimum=1, maximum=500),
        Setting("max_jobs", "Admitted jobs at once", "int", base.max_jobs, minimum=1, maximum=32, restart=True),
        Setting("data_path", "Data folder", "text", "", restart=True,
                help=f"Where voices and generated audio go. Empty = {base.state_dir}. Applies after a restart; "
                     f"files already stored are not moved. Settings and saved model connections stay in the standard folder."),
    ]


def make_config(base: Settings) -> Config | None:
    """None, so nothing is changeable at run time, unless SERVICE_ADMIN_PASSWORD is set."""
    return Config(base.state_dir / "settings.json", schema(base)) if base.admin_password else None


def live(base: Settings, config: Config | None):
    return LiveSettings(base, config, FIELDS) if config else base
