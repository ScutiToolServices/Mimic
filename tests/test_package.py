"""The scuti_mimic package with fake models (real ffmpeg)."""

import io
import json
import random
import wave

import httpx
import pytest

from scuti_mimic import (
    AlreadyExists,
    EngineFailed,
    HttpCloner,
    HttpTranscriber,
    ImpersonatorStore,
    InvalidInput,
    Mimic,
    NotFound,
    QuotaExceeded,
    check_reading,
    random_script,
)


def wav(seconds: float) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(24000)
        handle.writeframes(b"\x00\x00" * int(24000 * seconds))
    return out.getvalue()


class FakeCloner:
    async def speak(self, text, reference, reference_text):
        self.call = (text, reference_text)
        return wav(1)

    async def identity(self):
        return "fake"

    async def ready(self):
        return True


class FakeTranscriber:
    async def transcribe(self, audio):
        return "hello from the recording"

    async def identity(self):
        return "fake"

    async def ready(self):
        return True


def test_reading_is_done_only_near_the_end():
    script = "the cat sat on the warm stone wall early today"
    assert check_reading(script, "The cat sat, on the warm stone wall early today!").done
    early = check_reading(script, "the cat sat on the warm stone wall")
    assert early.progress == 0.8 and not early.done
    assert check_reading(script, "something else entirely").progress == 0


def test_random_script_length_and_bounds():
    assert 30 <= len(random_script(15, rng=random.Random(1)).text.split()) <= 55
    with pytest.raises(ValueError):
        random_script(31)


def test_store_keeps_owners_apart(tmp_path):
    store = ImpersonatorStore(tmp_path, max_per_owner=1)
    store.add("ann", "Me", wav(1), "words", 1)
    assert [v.name for v in store.list("ann")] == ["Me"] and store.list("bob") == []
    with pytest.raises(NotFound):
        store.get("bob", "Me")
    with pytest.raises(AlreadyExists):
        store.add("ann", "Me", wav(1), "words", 1)
    with pytest.raises(QuotaExceeded):
        store.add("ann", "Other", wav(1), "words", 1)
    for bad in ("marigold", "../x", ""):
        with pytest.raises(InvalidInput):
            store.add("ann", bad, wav(1), "words", 1)


async def test_create_and_speak(tmp_path):
    cloner = FakeCloner()
    mimic = Mimic(cloner, FakeTranscriber(), voices_dir=tmp_path)
    with pytest.raises(InvalidInput):
        await mimic.create("ann", "Me", wav(6), consent=False)
    with pytest.raises(InvalidInput):
        await mimic.create("ann", "Me", wav(3), consent=True)
    with pytest.raises(InvalidInput):
        await mimic.create("ann", "Me", wav(31), consent=True)
    made = await mimic.create("ann", "Me", wav(6), consent=True)
    assert made.transcript == "hello from the recording" and made.duration_s == pytest.approx(6, abs=0.1)
    speech = await mimic.speak("ann", "**Hi** there", "Me")
    assert speech.duration_s == 1 and cloner.call == ("Hi there", "hello from the recording")
    with pytest.raises(NotFound):
        await mimic.speak("bob", "Hi", "Me")


def test_built_in_models_use_separate_folders(tmp_path):
    mimic = Mimic(models_dir=tmp_path)
    assert mimic._cloner._folder == tmp_path / "audio8"
    assert mimic._transcriber._folder == tmp_path / "whisper"


async def test_http_connectors():
    seen = []

    def handle(request):
        seen.append(request)
        if request.url.path == "/v1/audio/transcriptions":
            return httpx.Response(200, json={"text": "heard"})
        body = json.loads(request.content)
        if body["input"] == "bad":
            return httpx.Response(422, text="/secret/path")
        if body["input"] == "junk":
            return httpx.Response(200, content=b"nope")
        return httpx.Response(200, content=wav(0.1))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        cloner = HttpCloner("http://router", "tok", client=client)
        assert (await cloner.speak("hi", b"ref", "said"))[:4] == b"RIFF"
        sent = json.loads(seen[-1].content)
        assert "voice" not in sent and sent["reference_text"] == "said"
        assert seen[-1].headers["authorization"] == "Bearer tok"
        with pytest.raises(InvalidInput) as caught:
            await cloner.speak("bad", b"ref", "said")
        assert "secret" not in str(caught.value)
        with pytest.raises(EngineFailed):
            await cloner.speak("junk", b"ref", "said")
        assert await HttpTranscriber("http://router", client=client).transcribe(wav(0.1)) == "heard"
