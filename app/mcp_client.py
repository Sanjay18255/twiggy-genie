"""A small MCP client over Streamable HTTP. Genie, the evals and the smoke tests all talk to /mcp through this,
so they use exactly the same tools and checks as Claude Desktop or MCP Inspector would."""
import json
from contextlib import asynccontextmanager
from typing import Any

from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client


class ToolCallError(Exception):
    pass


class TwiggyMCP:
    def __init__(self, session: ClientSession):
        self.session = session

    async def list_tools(self):
        return (await self.session.list_tools()).tools

    async def call(self, name: str, args: dict[str, Any] | None = None) -> tuple[bool, Any]:
        """Returns (ok, data). data is the structured result, or the error text when ok is False."""
        res = await self.session.call_tool(name, args or {})
        text = "".join(getattr(c, "text", "") for c in res.content)
        if res.is_error:
            return False, text
        data = res.structured_content
        if data is None:
            try:
                data = json.loads(text)
            except ValueError:
                data = text
        if isinstance(data, dict) and set(data) == {"result"}:
            data = data["result"]
        return True, data


@asynccontextmanager
async def connect(url: str, token: str):
    http = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
    async with http:
        async with streamable_http_client(url, http_client=http) as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield TwiggyMCP(session)
