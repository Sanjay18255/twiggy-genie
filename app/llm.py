"""Which models Genie uses, and in what order. Gemini first; Groq (app/groq.py) is the backup.
Swap providers by writing another class with the same stream()."""
import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from functools import lru_cache

from google import genai
from google.genai import errors, types

from app.config import GEMINI_API_KEY, GEMINI_FALLBACK_MODEL, GEMINI_MODEL, GROQ_API_KEY, GROQ_MODELS
from app.groq import Groq

log = logging.getLogger("genie.llm")
HEDGE_SECONDS = 4.0  # most calls start answering in 1-2 s; after this we also ask the other model

NETWORK_PAUSE = 0.7
DAY_LIMIT_PAUSE = 900     # a model whose daily quota is used up is skipped this long before we try it again


class LLMUnavailable(Exception):
    pass


def _network(e: BaseException) -> bool:
    """Timeouts and dropped connections. Matched by name because the Gemini SDK and Groq use different httpx packages."""
    return isinstance(e, (TimeoutError, OSError)) or any(c.__name__ == "TransportError" for c in type(e).__mro__)


def _retryable(e: BaseException) -> bool:
    return _network(e) or isinstance(e, (errors.APIError, StopAsyncIteration, json.JSONDecodeError))


class GenieLLM:
    """stream() yields ("text", str) while the model talks, then one ("final", parts, usage).
    ("restart",) means: forget the text so far, another model is starting the reply again."""

    def __init__(self):
        if not GEMINI_API_KEY and not GROQ_API_KEY:
            raise LLMUnavailable("No GEMINI_API_KEY or GROQ_API_KEY is set")
        self.client = GEMINI_API_KEY and genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(timeout=12_000))
        self.groq = GROQ_API_KEY and Groq(GROQ_API_KEY)
        self.models = list(dict.fromkeys(m for m in (GEMINI_MODEL, GEMINI_FALLBACK_MODEL) if m)) if self.client else []
        self.backups = GROQ_MODELS if self.groq else []
        self.skip_until: dict[str, float] = {}

    async def _open(self, model: str, contents, config, tools):
        """Start one call and wait for its first chunk."""
        if model in self.backups:
            answer = await self.groq.ask(model, config.system_instruction, contents, tools)

            async def nothing_more():
                return
                yield
            return model, answer, nothing_more()
        chunks = await self.client.aio.models.generate_content_stream(model=model, contents=contents, config=config)
        return model, await anext(chunks), chunks

    async def _first_to_answer(self, attempts: list[str], contents, config, tools):
        """Ask the next model when one fails, or as well when one is silent for HEDGE_SECONDS. First answer wins."""
        running: dict[asyncio.Task, str] = {}
        try:
            while attempts or running:
                if attempts:
                    model = attempts.pop(0)
                    running[asyncio.create_task(self._open(model, contents, config, tools))] = model
                done, _ = await asyncio.wait(running, timeout=HEDGE_SECONDS if attempts else None,
                                             return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    model = running.pop(task)
                    if not (e := task.exception()):
                        return task.result()
                    if not _retryable(e):
                        raise e
                    if re.search(r"PerDay|per day", str(e)):
                        self.skip_until[model] = time.monotonic() + DAY_LIMIT_PAUSE
                        attempts[:] = [m for m in attempts if m != model]
                    log.warning("%s failed: %s %s", model, type(e).__name__, getattr(e, "code", ""))
                    if _network(e):
                        await asyncio.sleep(NETWORK_PAUSE)  # a short drop would otherwise use up every attempt at once
            raise LLMUnavailable("The AI model is busy")
        finally:
            for task in running:
                task.cancel()

    async def stream(self, system: str, contents: list[types.Content], tools: list[dict]) -> AsyncIterator[tuple]:
        config = types.GenerateContentConfig(
            system_instruction=system, temperature=0,
            tools=[types.Tool(function_declarations=[types.FunctionDeclaration(**t) for t in tools])] if tools else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        now = time.monotonic()
        order = self.models + self.backups + self.models
        attempts = [m for m in order if self.skip_until.get(m, 0) <= now]
        while True:
            model, chunk, chunks = await self._first_to_answer(attempts, contents, config, tools)
            parts, usage, spoke = [], None, False
            try:
                while chunk is not None:
                    usage = chunk.usage_metadata or usage
                    cand = chunk.candidates[0] if chunk.candidates else None
                    for p in (cand.content.parts if cand and cand.content and cand.content.parts else []):
                        parts.append(p)  # kept whole: Gemini needs its thought signatures sent back
                        if p.text and not p.thought:
                            spoke = True
                            yield ("text", p.text)
                    chunk = await anext(chunks, None)
            except Exception as e:
                if not _retryable(e):
                    raise
                log.warning("%s stopped half way: %s", model, type(e).__name__)
                if not attempts:
                    raise LLMUnavailable("The AI model stopped half way") from None
                if spoke:
                    yield ("restart",)  # half a reply is already out: clear it, then let the next model answer
                continue
            yield ("final", parts, {"model": model,
                                    "input_tokens": getattr(usage, "prompt_token_count", 0) or 0,
                                    "output_tokens": (getattr(usage, "candidates_token_count", 0) or 0)
                                    + (getattr(usage, "thoughts_token_count", 0) or 0)})
            return


@lru_cache(maxsize=1)
def shared_llm() -> GenieLLM:
    """One client for the whole app, so connections are reused."""
    return GenieLLM()
