"""One FastAPI service: REST API + /mcp (Streamable HTTP, stateless) + Genie web app."""
import logging
from contextlib import asynccontextmanager

from anyio.to_thread import run_sync
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from mcp.server.transport_security import TransportSecuritySettings

from app.api import router
from app.chat import router as chat_router
from app.config import GEMINI_API_KEY, GROQ_API_KEY, ROOT
from app.db import session_scope
from app.mcp_server import mcp
from app.security import user_for_token
from app.seed import seed

logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per MCP call is too noisy

# Stateless + JSON responses: every MCP request stands alone, so any instance can serve it after a restart.
mcp_app = mcp.streamable_http_app(
    streamable_http_path="/mcp", stateless_http=True, json_response=True,
    # Host-header checks are for local servers reachable from a browser; /mcp needs a bearer token anyway.
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _token_ok(token: str | None) -> bool:
    with session_scope() as s:
        return user_for_token(s, token) is not None


class BearerAuthMiddleware:
    """Reject /mcp requests without a valid user token before they reach the MCP server."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp" and scope["method"] != "OPTIONS":
            auth = dict(scope["headers"]).get(b"authorization", b"").decode()
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
            if not await run_sync(_token_ok, token):
                resp = JSONResponse({"error": "unauthorized",
                                     "message": "Send Authorization: Bearer <token>. Get one from POST /api/eval/token."},
                                    status_code=401, headers={"WWW-Authenticate": "Bearer"})
                await resp(scope, receive, send)
                return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed()  # create tables + load dataset on first boot (idempotent)
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce API + MCP", version="1.0.0", lifespan=lifespan)
app.include_router(router)
app.include_router(chat_router)


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def home():
    return FileResponse(ROOT / "app" / "static" / "index.html", headers={"Cache-Control": "no-cache"})


@app.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)  # uptime checks often use HEAD
def healthz():
    # Names only, never keys: shows whether the deployment has its LLM providers set up.
    return {"ok": True, "llm": [n for n, key in (("gemini", GEMINI_API_KEY), ("groq", GROQ_API_KEY)) if key]}


app.add_middleware(BearerAuthMiddleware)
app.mount("/", mcp_app)  # serves /mcp; FastAPI routes above are matched first
