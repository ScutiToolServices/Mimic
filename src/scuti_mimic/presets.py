"""Four built-in characters shipped with the package.

Each has a fixed transcript that takes 10 to 15 seconds to say and a reference WAV
in ``presets/`` next to this module. A missing WAV means that preset is not offered.
"""

from __future__ import annotations

from pathlib import Path

from .models import Impersonator

_PRESETS = (
    {
        "name": "Marigold",
        "voice": "af_heart",
        "description": "A warm, gentle grandmotherly voice.",
        "transcript": "She tucked the quilt around the child's shoulders and hummed an old tune. Outside, the rain brushed the window, and a small lamp cast a warm circle across the floor.",
    },
    {
        "name": "Beatrix",
        "voice": "bf_isabella",
        "description": "A clear, poised English voice.",
        "transcript": "The garden party began at three, just as the light began to fade. Be careful with the yellow cups, she said, and leave a little room for the pear tart.",
    },
    {
        "name": "Tobias",
        "voice": "am_puck",
        "description": "A gravelly, friendly American voice.",
        "transcript": "He wound the old pocket watch and set it on the wooden sill. From the porch he could hear a bicycle bell, then the crunch of shoes on the gravel.",
    },
    {
        "name": "Rowan",
        "voice": "bm_fable",
        "description": "A deep, calm British voice.",
        "transcript": "The train rolled through the valley at the edge of the wood. Thin clouds hung above the fields, and the last light flashed on the roof of a distant barn.",
    },
)

_PRESET_DIR = Path(__file__).with_name("presets")


def preset_impersonators() -> list[Impersonator]:
    """The built-in characters whose reference WAV files are present."""
    results: list[Impersonator] = []
    for item in _PRESETS:
        wav = _PRESET_DIR / f"{item['name'].lower()}.wav"
        if not wav.is_file():
            continue
        try:
            duration = _duration(wav.read_bytes())
        except Exception:
            continue
        results.append(
            Impersonator(
                name=item["name"],
                preset=True,
                description=item["description"],
                transcript=item["transcript"],
                duration_s=duration,
                created_at=None,
            )
        )
    return results


def preset_wav(name: str) -> bytes | None:
    """The reference WAV for a preset name, or None when it is not offered."""
    key = name.lower()
    if key not in {item["name"].lower() for item in _PRESETS}:
        return None
    wav = _PRESET_DIR / f"{key}.wav"
    if not wav.is_file():
        return None
    return wav.read_bytes()


def _duration(wav: bytes) -> float:
    import wave
    from io import BytesIO

    with wave.open(BytesIO(wav), "rb") as handle:
        return handle.getnframes() / handle.getframerate()
