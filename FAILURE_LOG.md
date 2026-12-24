# Failure log
Every test/eval failure: what failed, why, what changed. (Walkthrough asks for one eval failure and what you changed.)

| Date | What failed | Cause | Fix |
|---|---|---|---|
| 23 Dec | `from mcp.server.fastmcp import FastMCP` would fail | Installed SDK is mcp 2.4.1, where FastMCP was renamed `MCPServer` (module raises a migration error) | Read the installed SDK source; used `mcp.server.mcpserver.MCPServer` and `ToolError` |
| 23 Dec | First smoke test: `curl /api/eval/token` got no response | Server still starting (seeding 3,000 dishes on first boot) when curl ran | Retried after start-up; tests now wait for `/healthz` before running |
| 24 Dec | First real Gemini call returned 404 | `gemini-2.5-flash` is closed to new API users | Tested tool calling on 6 models, one call each: 3.1-flash-lite (1.1 s), 3.5-flash-lite (6.4 s) and 3.6-flash (17.7 s) worked; 3.5-flash, 3.7-flash and 3.8-flash timed out at 40 s. Default is now 3.5-flash-lite until the evals decide |
| 24 Dec | The three test logins in the README returned 422 | `EmailStr` rejects the reserved `.test` domain, and no test covered login | Login takes plain text; added a test that logs in with all three. Found by clicking through the page |
| 24 Dec | "nut free" and "no nuts" were ignored in chat, and "nuts" in a profile did not block peanuts | "nut" was missing from the word list, and "nuts" meant tree nuts only | Both words now block peanuts and tree nuts |
