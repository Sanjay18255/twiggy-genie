# Failure log
Every test/eval failure: what failed, why, what changed. (Walkthrough asks for one eval failure and what you changed.)

| Date | What failed | Cause | Fix |
|---|---|---|---|
| 23 Dec | `from mcp.server.fastmcp import FastMCP` would fail | Installed SDK is mcp 2.4.1, where FastMCP was renamed `MCPServer` (module raises a migration error) | Read the installed SDK source; used `mcp.server.mcpserver.MCPServer` and `ToolError` |
| 23 Dec | First smoke test: `curl /api/eval/token` got no response | Server still starting (seeding 3,000 dishes on first boot) when curl ran | Retried after start-up; tests now wait for `/healthz` before running |
