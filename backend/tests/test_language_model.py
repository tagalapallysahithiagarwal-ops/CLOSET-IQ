import asyncio
import os
import httpx
from app.services import language_model


def test_language_model_uses_retrieved_context_and_responses_api(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    captured = {}

    def respond(request):
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["payload"] = __import__("json").loads(request.content)
        return httpx.Response(200, json={"output": [{"type":"message", "content":[{"type":"output_text", "text":"Try the white shirt with the blue jeans."}]}]})

    transport = httpx.MockTransport(respond)
    real_client = httpx.AsyncClient

    def make_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr(language_model.httpx, "AsyncClient", make_client)
    answer = asyncio.run(language_model.phrase_wardrobe_answer("What can I wear?", "Use white shirt and blue jeans.", [{"id":1,"name":"White shirt","category":"shirt"}]))
    assert answer == "Try the white shirt with the blue jeans."
    assert captured["url"].endswith("/v1/responses")
    assert captured["auth"] == "Bearer test-key"
    assert captured["payload"]["store"] is False
    assert captured["payload"]["model"] == "test-model"
    assert "White shirt" in str(captured["payload"]["input"])


def test_language_model_returns_none_without_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert asyncio.run(language_model.phrase_wardrobe_answer("question", "grounded answer", [])) is None
