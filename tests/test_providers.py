"""OpenAI speech to text."""

import httpx

from scuti_mimic import OpenAITranscriber


async def test_openai_transcription_names_the_model_and_reads_the_text():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"text": "hello"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    connector = OpenAITranscriber("m1", "k", client=client)
    assert await connector.transcribe(b"RIFF0000WAVE") == "hello"
    assert str(seen[0].url) == "https://api.openai.com/v1/audio/transcriptions"
    assert seen[0].headers["authorization"] == "Bearer k" and b"m1" in seen[0].content
    assert await connector.identity() == "http:https://api.openai.com:m1"
    assert str(seen[1].url) == "https://api.openai.com/v1/models/m1"
