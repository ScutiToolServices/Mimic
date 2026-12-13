"""Write the four built-in preset WAVs with the Paradee library.

Usage::

    python tools/make_presets.py <paradee-weights-folder>

The folder holds the downloaded Paradee weights (onnx/paradee_int8.onnx and
config.json). Pass ``--download`` to pull the weights from Hugging Face first
(requires network and ``scuti-tts-paradee``).

Writes ``src/scuti_mimic/presets/<name lower-case>.wav`` for Marigold,
Beatrix, Tobias and Rowan, using their paradee voices.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import scuti_tts_paradee

PRESETS = [
    ("Marigold", "af_heart", "She tucked the quilt around the child's shoulders and hummed an old tune. Outside, the rain brushed the window, and a small lamp cast a warm circle across the floor."),
    ("Beatrix", "bf_isabella", "The garden party began at three, just as the light began to fade. Be careful with the yellow cups, she said, and leave a little room for the pear tart."),
    ("Tobias", "am_puck", "He wound the old pocket watch and set it on the wooden sill. From the porch he could hear a bicycle bell, then the crunch of shoes on the gravel."),
    ("Rowan", "bm_fable", "The train rolled through the valley at the edge of the wood. Thin clouds hung above the fields, and the last light flashed on the roof of a distant barn."),
]


async def _main(weights: Path, download: bool) -> None:
    if download:
        await scuti_tts_paradee.download(weights)
    paradee = await scuti_tts_paradee.Paradee.load(weights)
    out_dir = Path(__file__).resolve().parent.parent / "src" / "scuti_mimic" / "presets"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, voice, text in PRESETS:
        if voice not in paradee.voices:
            raise SystemExit(f"Paradee has no voice {voice!r}; available: {', '.join(paradee.voices)}")
        wav = await paradee.synthesize(text, voice=voice)
        (out_dir / f"{name.lower()}.wav").write_bytes(wav)


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the built-in preset WAVs with Paradee.")
    parser.add_argument("weights", help="Folder holding the downloaded Paradee weights.")
    parser.add_argument("--download", action="store_true", help="Download the Paradee weights first.")
    args = parser.parse_args()
    asyncio.run(_main(Path(args.weights), args.download))


if __name__ == "__main__":
    main()
