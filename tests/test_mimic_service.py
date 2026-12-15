"""The HTTP service with fake models (real ffmpeg)."""

import base64

import pytest
from starlette.testclient import TestClient

from scuti_mimic import Mimic
from scuti_mimic.service.app import build_app
from scuti_mimic.service.config import Settings

from .test_package import FakeCloner, FakeTranscriber, wav
from tests.ready import ready

ANN = {"X-Requester-Username": "ann", "X-Internal-Token": "tok"}
BOB = {"X-Requester-Username": "bob", "X-Internal-Token": "tok"}


@pytest.fixture
def client(tmp_path):
    factory = lambda: Mimic(FakeCloner(), FakeTranscriber(), voices_dir=tmp_path / "voices")  # noqa: E731
    with TestClient(build_app(ready(Settings(data_dir=tmp_path)), factory)) as test_client:
        yield test_client


def test_voice_and_speech_are_private(client):
    audio = base64.b64encode(wav(6)).decode()
    body = {"name": "Me", "audio": audio, "consent": True}
    assert client.get("/health").json() == {"ok": True, "ready": True}
    assert client.post("/api/voices", json=body).status_code == 401  # no token
    assert client.post("/api/voices", json={**body, "consent": False}, headers=ANN).status_code == 400
    assert client.post("/api/voices", json={**body, "extra": 1}, headers=ANN).status_code == 422
    assert client.post("/api/voices", json=body, headers=ANN).status_code == 200
    assert client.post("/api/voices", json=body, headers=ANN).status_code == 409
    assert [v["name"] for v in client.get("/api/voices", headers=ANN).json()["voices"]][-1] == "Me"
    assert "Me" not in [v["name"] for v in client.get("/api/voices", headers=BOB).json()["voices"]]

    spoken = client.post("/api/speak", json={"text": "Hello", "voice": "Me"}, headers=ANN).json()
    url = f"/api/files/{spoken['file_id']}"
    assert client.get(url, headers=ANN).headers["content-type"] == "audio/mpeg"
    assert client.get(url, headers=BOB).status_code == 404
    assert client.post("/api/speak", json={"text": "Hi", "voice": "Me"}, headers=BOB).status_code == 404
    assert client.delete("/api/voices/Me", headers=BOB).status_code == 404
    assert client.delete("/api/voices/Me", headers=ANN).status_code == 200


def test_reading_routes_and_studio(client):
    audio = base64.b64encode(wav(2)).decode()
    assert client.get("/api/script?seconds=12", headers=ANN).json()["text"]
    assert client.get("/api/script?seconds=99", headers=ANN).status_code == 400
    assert client.post("/api/transcribe", json={"audio": audio}, headers=ANN).json()["text"]
    check = client.post("/api/check", json={"script": "hello from the recording", "audio": audio}, headers=ANN)
    assert check.json()["done"] is True
    assert client.post("/api/transcribe", json={"audio": "%%"}, headers=ANN).status_code == 400
    for path in ("/studio", "/studio/studio.js", "/studio/studio.css"):
        reply = client.get(path)
        assert reply.status_code == 200 and "default-src 'self'" in reply.headers["content-security-policy"]


def test_tokens_guard_the_api(tmp_path):
    settings = Settings(data_dir=tmp_path)
    with TestClient(build_app(settings, lambda: Mimic(FakeCloner(), FakeTranscriber()))) as client:
        # Before setup: /api guarded (403), /health open
        assert client.get("/api/voices", headers=ANN).status_code == 403  # setup required
        assert client.get("/health").status_code == 200
