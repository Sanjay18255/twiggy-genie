"""How the LLM wrapper copes with a slow or failing model. Uses a stand-in client, no API key needed."""
import asyncio
import time
from types import SimpleNamespace as NS

import pytest
from google.genai import errors, types

from app import llm


def make(monkeypatch, behaviour):
    """behaviour: model -> delay in seconds before it answers, or an exception to raise."""
    monkeypatch.setattr(llm, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(llm, "HEDGE_SECONDS", 0.1)
    g = llm.GeminiLLM()
    g.models, asked = list(behaviour), []

    async def generate_content_stream(model, contents, config):
        asked.append(model)
        b = behaviour[model]
        if isinstance(b, Exception):
            raise b

        async def chunks():
            await asyncio.sleep(b)
            yield types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(parts=[types.Part(text=model)]))])
        return chunks()
    g.client = NS(aio=NS(models=NS(generate_content_stream=generate_content_stream)))

    def ask():
        async def go():
            return [e async for e in g.stream("s", [], [])]
        start = time.time()
        return asyncio.run(go()), time.time() - start, asked
    return ask


BUSY = errors.ClientError(429, {"error": {"message": "busy"}})


def test_fast_model_is_the_only_one_asked(monkeypatch):
    events, _, asked = make(monkeypatch, {"a": 0, "b": 0})()
    assert events[0] == ("text", "a") and asked == ["a"]


def test_silent_model_does_not_hold_up_the_reply(monkeypatch):
    events, seconds, _ = make(monkeypatch, {"a": 5, "b": 0})()
    assert events[-1][2]["model"] == "b" and seconds < 1


def test_busy_model_falls_back_at_once(monkeypatch):
    events, seconds, asked = make(monkeypatch, {"a": BUSY, "b": 0})()
    assert events[0] == ("text", "b") and asked == ["a", "b"] and seconds < 0.1


def test_all_busy_is_reported(monkeypatch):
    with pytest.raises(llm.LLMUnavailable):
        make(monkeypatch, {"a": BUSY, "b": BUSY})()


def test_model_with_no_quota_left_today_is_skipped(monkeypatch):
    used_up = errors.ClientError(429, {"error": {"message": "quota", "details": [{"quotaId": "GenerateRequestsPerDayPerProject"}]}})
    ask = make(monkeypatch, {"a": used_up, "b": 0})
    ask()
    _, _, asked = ask()
    assert asked == ["a", "b", "b"]
