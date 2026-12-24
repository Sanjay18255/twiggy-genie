"""The only file that knows which LLM we use. Swap providers by writing another class with the same stream()."""
import logging
from collections.abc import AsyncIterator

from google import genai
from google.genai import errors, types

from app.config import GEMINI_API_KEY, GEMINI_FALLBACK_MODEL, GEMINI_MODEL

log = logging.getLogger("genie.llm")


class LLMUnavailable(Exception):
    pass


class GeminiLLM:
    """stream() yields ("text", str) while the model talks, then one ("final", parts, usage)."""

    def __init__(self):
        if not GEMINI_API_KEY:
            raise LLMUnavailable("GEMINI_API_KEY is not set")
        self.client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(timeout=12_000))
        self.models = list(dict.fromkeys(m for m in (GEMINI_MODEL, GEMINI_FALLBACK_MODEL) if m))

    async def stream(self, system: str, contents: list[types.Content], tools: list[dict]) -> AsyncIterator[tuple]:
        config = types.GenerateContentConfig(
            system_instruction=system, temperature=0,
            tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**t) for t in tools])] if tools else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        for model in self.models * 2:  # a busy or hanging model often answers on the second round
            parts, usage, spoke = [], None, False
            try:
                async for chunk in await self.client.aio.models.generate_content_stream(
                        model=model, contents=contents, config=config):
                    usage = chunk.usage_metadata or usage
                    cand = chunk.candidates[0] if chunk.candidates else None
                    for p in (cand.content.parts if cand and cand.content and cand.content.parts else []):
                        parts.append(p)  # kept whole: Gemini needs its thought signatures sent back
                        if p.text and not p.thought:
                            spoke = True
                            yield ("text", p.text)
                yield ("final", parts, {"model": model,
                                        "input_tokens": getattr(usage, "prompt_token_count", 0) or 0,
                                        "output_tokens": (getattr(usage, "candidates_token_count", 0) or 0)
                                        + (getattr(usage, "thoughts_token_count", 0) or 0)})
                return
            except (errors.APIError, TimeoutError, OSError) as e:
                log.warning("%s failed: %s %s", model, type(e).__name__, getattr(e, "code", ""))
                if spoke:  # half a reply is already on screen; don't start a second one
                    break
            except Exception as e:  # httpx timeouts differ between SDK versions
                if "timeout" not in type(e).__name__.lower():
                    raise
                log.warning("%s timed out", model)
                if spoke:
                    break
        raise LLMUnavailable("The AI model is busy")
