"""HTTP side of Genie: streamed chat, chat history and live order tracking (all Server-Sent Events)."""
import asyncio
import json
import logging
import time
from collections import defaultdict, deque

from anyio.to_thread import run_sync
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app import agent
from app.api import Token, run
from app.config import CHAT_PER_MINUTE_IP
from app.llm import shared_llm
from app.models import ChatMessage, ChatState
from app.services import cart as cart_svc
from app.services import orders

log = logging.getLogger("genie")
router = APIRouter(prefix="/api")
llm_factory = shared_llm
_turns: set[asyncio.Task] = set()  # keeps running turns from being garbage collected
_ip_hits: dict[str, deque] = defaultdict(deque)
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=500)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


def _ip_busy(request: Request) -> bool:
    """Eval tokens are free to create, so a per-user limit alone could be side-stepped."""
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0].strip()
    now = time.monotonic()
    if len(_ip_hits) > 5000:
        _ip_hits.clear()
    hits = _ip_hits[ip]
    while hits and hits[0] < now - 60:
        hits.popleft()
    hits.append(now)
    return len(hits) > CHAT_PER_MINUTE_IP


@router.post("/chat")
async def chat(body: ChatIn, request: Request, token: Token):
    user_id = await run_sync(lambda: run(token, lambda s, u: u.id))
    limit = "Too many messages from this network. Please wait a minute." if _ip_busy(request) \
        else await run_sync(agent.over_limit, user_id)
    if limit:
        raise HTTPException(429, limit)
    # Genie calls this same server's public MCP endpoint, like any other MCP client.
    mcp_url = f"http://127.0.0.1:{request.scope['server'][1]}/mcp"
    queue: asyncio.Queue = asyncio.Queue()

    async def work():
        # Runs apart from the response, so a closed browser tab can't stop an order half way.
        try:
            async for ev in agent.run_turn(user_id, token, body.message.strip(), mcp_url, llm_factory):
                await queue.put(ev)
        except Exception:
            log.exception("chat turn failed")
            await queue.put({"type": "error", "text": "Something went wrong on my side. Please try again."})
        finally:
            await queue.put(None)

    task = asyncio.create_task(work())
    _turns.add(task)
    task.add_done_callback(_turns.discard)

    async def stream():
        while (ev := await queue.get()) is not None:
            yield _sse(ev)
    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/chat")
def history(token: Token):
    return run(token, lambda s, u: [{"role": m.role, "text": m.text, "at": orders._utc(m.created_at).isoformat()} for m in reversed(s.scalars(
        select(ChatMessage).where(ChatMessage.user_id == u.id).order_by(ChatMessage.id.desc()).limit(40)).all())])


@router.delete("/chat")
def new_chat(token: Token):
    """Start over: forget the conversation and empty the cart. Orders stay."""
    def _clear(s, u):
        s.execute(delete(ChatMessage).where(ChatMessage.user_id == u.id))
        s.execute(delete(ChatState).where(ChatState.user_id == u.id))
        return cart_svc.clear(s, u)
    return run(token, _clear)


@router.get("/orders/{order_id}/live")
async def live(order_id: int, request: Request, token: Token):
    """Pushes the order whenever its status changes, until it is delivered or cancelled."""
    def get():
        return run(token, orders.track, order_id).model_dump(mode="json")
    first = await run_sync(get)

    async def stream():
        order, last = first, None
        while True:
            if order["status"] != last:
                last = order["status"]
                yield _sse({"type": "status", "order": order})
            if last in ("DELIVERED", "CANCELLED") or await request.is_disconnected():
                return
            await asyncio.sleep(10)
            yield ": still here\n\n"  # keeps proxies from closing the connection
            order = await run_sync(get)
    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)
