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
    g = llm.GenieLLM()
    g.models, g.backups, asked = list(behaviour), [], []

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


def test_tool_calls_are_translated_for_groq():
    from app.groq import to_messages
    call = types.Part(function_call=types.FunctionCall(name="get_menu", args={"restaurant_id": "R001"}))
    result = types.Part(function_response=types.FunctionResponse(name="get_menu", response={"result": 1}))
    m = to_messages("rules", [types.Content(role="user", parts=[types.Part(text="hi")]), types.Content(role="model", parts=[call, call]),
                              types.Content(role="user", parts=[result, result]), types.Content(role="model", parts=[types.Part(text="ok")])])
    assert [x["role"] for x in m] == ["system", "user", "assistant", "tool", "tool", "assistant"]
    assert [c["id"] for c in m[2]["tool_calls"]] == [m[3]["tool_call_id"], m[4]["tool_call_id"]]


def test_groq_answers_when_gemini_is_busy(monkeypatch):
    monkeypatch.setattr(llm, "GEMINI_API_KEY", "test")
    monkeypatch.setattr(llm, "GROQ_API_KEY", "test")
    g = llm.GenieLLM()

    async def busy(**_):
        raise BUSY

    async def ask(model, *_):
        return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(parts=[types.Part(text="from groq")]))])
    g.client, g.groq = NS(aio=NS(models=NS(generate_content_stream=busy))), NS(ask=ask)

    async def go():
        return [e async for e in g.stream("s", [], [])]
    events = asyncio.run(go())
    assert events[0] == ("text", "from groq") and events[-1][2]["model"] == g.backups[0]


@pytest.mark.parametrize("package", ["httpx", "httpx2"])
def test_short_connection_drop_is_survived(monkeypatch, package):
    import importlib
    monkeypatch.setattr(llm, "NETWORK_PAUSE", 0.01)
    drop = importlib.import_module(package).ConnectError("nodename nor servname provided")
    events, _, _ = make(monkeypatch, {"a": drop, "b": 0})()
    assert events[0] == ("text", "b")
    with pytest.raises(llm.LLMUnavailable):  # a long outage gives the friendly message, not a crash
        make(monkeypatch, {"a": drop, "b": drop})()


def test_model_that_stops_half_way_is_replaced(monkeypatch):
    monkeypatch.setattr(llm, "GEMINI_API_KEY", "test")
    g = llm.GenieLLM()
    g.models, g.backups = ["a", "b"], []

    async def generate_content_stream(model, contents, config):
        async def chunks():
            yield types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(parts=[types.Part(text=model)]))])
            if model == "a":
                raise errors.ServerError(503, {"error": {"message": "overloaded"}})
        return chunks()
    g.client = NS(aio=NS(models=NS(generate_content_stream=generate_content_stream)))

    async def go():
        return [e async for e in g.stream("s", [], [])]
    events = asyncio.run(go())
    assert events[:3] == [("text", "a"), ("restart",), ("text", "b")]
    assert [p.text for p in events[-1][1]] == ["b"]
