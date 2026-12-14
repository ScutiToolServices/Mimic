"""Compare a spoken transcript with a script, word by word, in order."""

from __future__ import annotations

import difflib
import re

from .models import ReadingCheck

_PUNCT = re.compile(r"[^\w\s]+")


def _words(text: str) -> list[str]:
    return [_PUNCT.sub("", w).strip() for w in text.lower().split() if _PUNCT.sub("", w).strip()]


def check_reading(script: str, heard: str) -> ReadingCheck:
    """Compare *heard* with *script*.

    Words are compared lower-case without punctuation, in order. ``progress`` is the
    number of matched script words divided by the number of script words. ``done`` is
    true when ``progress >= 0.8`` and at least one of the last two script words is
    matched.
    """
    script_words = _words(script)
    heard_words = _words(heard)
    if not script_words:
        return ReadingCheck(heard=heard, progress=0.0, done=False)

    matcher = difflib.SequenceMatcher(None, script_words, heard_words, autojunk=False)
    matched_indices: set[int] = set()
    for block in matcher.get_matching_blocks():
        matched_indices.update(range(block.a, block.a + block.size))
    matched_script = len(matched_indices)
    progress = matched_script / len(script_words)
    done = progress >= 0.8
    if done and len(script_words) >= 2:
        done = any(i in matched_indices for i in range(len(script_words) - 2, len(script_words)))
    return ReadingCheck(heard=heard, progress=progress, done=done)
