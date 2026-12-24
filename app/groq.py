"""Groq as a backup provider. Translates between the Gemini message types Genie uses and Groq's OpenAI-style API."""
import json

import httpx
from google.genai import errors, types

# Lets a Gemini model carry on a conversation in which another model made the tool calls:
# https://ai.google.dev/gemini-api/docs/thought-signatures
FOREIGN_CALL = b"skip_thought_signature_validator"


def to_messages(system: str, contents: list[types.Content]) -> list[dict]:
    out, waiting, n = [{"role": "system", "content": system}], [], 0
    for c in contents:
        text = "".join(p.text for p in c.parts if p.text and not p.thought)
        calls = [p.function_call for p in c.parts if p.function_call]
        results = [p.function_response for p in c.parts if p.function_response]
        if calls:
            waiting = [f"call_{n + i}" for i in range(len(calls))]  # results come back in the same order
            n += len(calls)
            out.append({"role": "assistant", "content": text or None, "tool_calls": [
                {"id": i, "type": "function", "function": {"name": f.name, "arguments": json.dumps(f.args or {})}}
                for i, f in zip(waiting, calls)]})
        elif results:
            out += [{"role": "tool", "tool_call_id": i, "content": json.dumps(r.response, ensure_ascii=False, default=str)}
                    for i, r in zip(waiting, results)]
        elif text:
            out.append({"role": "assistant" if c.role == "model" else "user", "content": text})
    return out


class Groq:
    def __init__(self, api_key: str):
        self.http = httpx.AsyncClient(base_url="https://api.groq.com/openai/v1", timeout=12,
                                      headers={"Authorization": f"Bearer {api_key}"})

    async def ask(self, model: str, system: str, contents: list[types.Content], tools: list[dict]) -> types.GenerateContentResponse:
        body = {"model": model, "temperature": 0, "messages": to_messages(system, contents)}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                               "parameters": t["parameters_json_schema"]}} for t in tools]
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"
        r = await self.http.post("/chat/completions", json=body)
        if r.status_code != 200:
            try:
                detail = r.json()
            except ValueError:
                detail = {"error": {"message": r.text[:300]}}
            raise errors.APIError(r.status_code, detail)
        data = r.json()
        msg, usage = data["choices"][0]["message"], data.get("usage", {})
        parts = [types.Part(text=msg["content"])] if msg.get("content") else []
        for call in msg.get("tool_calls") or []:
            parts.append(types.Part(thought_signature=FOREIGN_CALL, function_call=types.FunctionCall(
                name=call["function"]["name"], args=json.loads(call["function"]["arguments"] or "{}") or {})))
        return types.GenerateContentResponse(
            candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=usage.get("prompt_tokens", 0), candidates_token_count=usage.get("completion_tokens", 0)))
