"""Audio conversion: any audio ffmpeg reads to 24 kHz mono 16-bit WAV, and WAV to MP3.

ffmpeg runs as a bounded, cancel-safe asyncio subprocess fed by stdin, so an input
can never make ffmpeg open other files or URLs.
"""

from __future__ import annotations

import asyncio
import math
from contextlib import suppress

from .errors import EngineFailed, InvalidInput

SAMPLE_RATE = 24000
PCM_BYTES_PER_SECOND = SAMPLE_RATE * 2  # mono, 16-bit

# Raw PCM bytes: RIFF, size, WAVE, fmt(16), 1, 1, rate(24000), byte_rate(48000), align(2), bits(16), data, size.
WAV_HEADER = (
    b"RIFF----WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    b"\xc0\x5d\x00\x00\x80\xbb\x00\x00\x02\x00\x10\x00"
    b"data----"
)

_MAX_MP3_BYTES = 50 * 1024 * 1024


def wrap_wav(pcm: bytes) -> bytes:
    """Wrap 24 kHz mono s16le PCM bytes as a WAV file."""
    header = bytearray(WAV_HEADER)
    header[4:8] = (len(pcm) + 36).to_bytes(4, "little")
    header[40:44] = len(pcm).to_bytes(4, "little")
    return bytes(header) + pcm


async def _run_ffmpeg(
    ffmpeg: str,
    args: list[str],
    *,
    input: bytes,
    timeout_s: float,
    cap: int | None = None,
    oversize: bool = False,
) -> bytes:
    """Run ffmpeg feeding *input* on stdin, bounded in time and output size.

    Kills and reaps ffmpeg on cancellation or timeout. When *oversize* is set and
    the output passes *cap*, that is an ``InvalidInput`` (the source was too long).
    """
    try:
        process = await asyncio.create_subprocess_exec(
            ffmpeg, "-v", "error", "-nostdin", "-protocol_whitelist", "pipe",
            "-i", "pipe:0", *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        raise EngineFailed("Audio conversion is unavailable.") from error
    async def feed() -> None:
        try:
            for offset in range(0, len(input), 65536):
                process.stdin.write(input[offset:offset + 65536])
                await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            process.stdin.close()

    writer = asyncio.create_task(feed())
    data = bytearray()
    try:
        async with asyncio.timeout(timeout_s):
            while chunk := await process.stdout.read(65536):
                if cap is not None and len(data) + len(chunk) > cap:
                    if oversize:
                        raise InvalidInput("That audio is too long.")
                    raise EngineFailed("Audio conversion is too large. Try again.")
                data.extend(chunk)
            await writer
            if await process.wait() != 0:
                raise InvalidInput("That file is not audio Mimic can read.")
    except TimeoutError as error:
        raise EngineFailed("Audio conversion took too long. Try again.") from error
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
        writer.cancel()
        with suppress(asyncio.CancelledError):
            await writer
        process.stdin.close()
        while await process.stdout.read(65536):
            pass
        await process.wait()
    return bytes(data)


async def to_wav(data: bytes, *, ffmpeg: str, max_seconds: float) -> tuple[bytes, float]:
    """Convert any audio *data* to 24 kHz mono 16-bit WAV bytes plus its duration.

    Longer than *max_seconds* raises ``InvalidInput``.
    """
    if not math.isfinite(max_seconds) or max_seconds <= 0:
        raise InvalidInput("The audio duration limit must be positive and finite.")
    cap = int(max_seconds * SAMPLE_RATE) * 2
    pcm = await _run_ffmpeg(
        ffmpeg,
        ["-t", f"{max_seconds + 1:g}", "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-"],
        input=data,
        timeout_s=110,
        cap=cap,
        oversize=True,
    )
    duration = len(pcm) / PCM_BYTES_PER_SECOND
    return wrap_wav(pcm), duration


async def to_mp3(wav: bytes, *, ffmpeg: str) -> bytes:
    """Encode WAV bytes to MP3 bytes."""
    return await _run_ffmpeg(
        ffmpeg,
        ["-f", "mp3", "-"],
        input=wav,
        timeout_s=110,
        cap=_MAX_MP3_BYTES,
    )
