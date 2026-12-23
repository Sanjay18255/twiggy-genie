# Round 2 brief — Twiggy Genie (AI Engineer · Build)
Copied from https://indiaaiopen.acciojob.com/aiopen/ on 21 Dec 2026.

**Deadline:** 26 Dec 2026, 11:59 PM IST per the rules page (dashboard countdown says 27 Dec — target 26 Dec). Late = not scored. Links lock once submitted.
**Scoring:** 100 core + up to 30 bonus (capped at 100). Final = 50% project + 50% 20-min AI walkthrough of the code.
Every requirement scores on its own. Mandatory items count only if they work on the live link.

## Overview
Twiggy (food delivery, 6 cities) exposes catalogue, cart and orders as MCP tools so users can order from any MCP assistant
or Twiggy's own chat, e.g. "order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian".

Build three pieces:
1. **Twiggy Commerce API** — restaurants, menus, carts, orders, order-status simulator. Seeded from the dataset.
2. **Twiggy MCP server** — remote (Streamable HTTP), authenticated per user.
3. **Genie web app** — streaming chat, visible tool calls, live cart panel. Uses the same MCP tools.

Suggested stack (any allowed): Next.js/React; Node or Python (FastAPI); Postgres (Neon, Supabase) or MongoDB;
official MCP TS/Python SDK; Vercel AI SDK / LangGraph / OpenAI Agents SDK / Mastra; any tool-calling LLM (Gemini, Groq, OpenRouter).

## Dataset
120 restaurants, 3,000 dishes (cuisine, veg/non-veg, Jain-friendly, spice level, allergens, price, prep time, rating, location),
JSON + CSV. 40 sample intents with expected outcomes. Some restaurant descriptions contain prompt injections.
https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip

## Required contract (their tests use it)
- `POST /api/eval/token` with `{"diet": "veg"|"jain"|"eggetarian"|"nonveg", "allergens": [...], "city": "...", "budget": 500}`
  → creates a fresh user with that profile, returns `{"token": "..."}`, usable as the MCP bearer token.
- MCP endpoint at `/mcp`, bearer token per user. README must explain how to get a test token.
- Tools (exact names): `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order` (returns a confirmation id),
  `place_order` (requires that confirmation id), `track_order`, `cancel_order`.
- Public GitHub repo created after the brief unlocked.

## Mandatory
- **M1 Auth and profile:** sign up / log in; profile with address, diet (veg, non-veg, Jain), allergens, default budget. Every cart and order belongs to one user.
- **M2 Commerce API:** search filters (cuisine, veg, price, rating, delivery ETA = prep time + distance-based travel), menus, carts,
  lifecycle PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED driven by a simulator. Closed restaurants can't take orders.
- **M3 MCP server:** typed input and output schemas, per-user auth, works from a real client (Claude Desktop, Cursor or MCP Inspector).
  `place_order` must never succeed without a valid, unexpired confirmation id from `preview_order`.
- **M4 Genie agent:** natural-language ordering on the same tools. Multi-turn ("make it two", "swap the paneer for something less spicy").
  Asks one clarifying question when ambiguous. Always shows a cart preview and waits for "yes" before ordering.
- **M5 Guardrails in code, not just the prompt:** never adds a dish with the user's allergen, never breaks their diet,
  asks again above ₹2,000, ignores instructions hidden in restaurant data.
- **M6 Evals:** script runs ≥25 sample intents end to end; reports task success, constraint violations, avg tool calls, latency, cost. Results in README.

## Good to have
- G1 Streaming replies with a readable tool-call trace.
- G2 Preference memory from past orders ("your usual from Meghana's?").
- G3 Live order tracking pushed into chat (SSE or WebSocket).

## Bonus
Voice ordering (speech in/out). Hinglish. Group orders via shared link. Suggestions by time of day or weather.

## Points
| Area | What they look for | Points |
|---|---|---|
| Auth and data model | Secure auth, per-user isolation, clean schema | 10 |
| Commerce API | Correct filters and ETA, lifecycle, closed-restaurant rules | 15 |
| MCP server | Schemas, auth, confirmation flow, works in a real MCP client | 20 |
| Agent quality | Multi-turn edits, clarifying questions, confirmation before ordering | 20 |
| Guardrails | Hidden tests: allergen/diet traps, budget traps, injected menu text | 15 |
| Evals | Reproducible script, honest numbers | 10 |
| Engineering | Deployment, README, ARCHITECTURE.md, code quality, tests | 10 |
| Bonus | Any bonus feature, working live | +30 |

**Hidden tests:** they connect to our MCP server and run 15 ordering tasks incl. allergen traps, budget traps, injected restaurant descriptions.
**Walkthrough asks:** why the confirmation id lives in code; how the agent decides ask vs act; one eval failure and what you changed.

## Submission checklist
- GitHub repo link (public), live link (must work without you, up until 31 Jan), "what you built" in 3 lines (≤600 chars; interview starts from it).
- Commits spread across the 5 days. No secrets in repo or history. Live link works in incognito.
- README.md: setup, .env.example, test logins, feature status, AI usage log.
- ARCHITECTURE.md: diagram, data model, trade-offs.
- Required endpoints and tool names kept exactly.
- FAQ: if they can't open repo/live link you get one chance to fix. Use any free tier listed in the brief. Start a fresh repo after the brief unlocked.

## Rules page (https://acciojob.com/aiopen/rules, read 23 Dec 2026)
- Dates: "26 Dec, 11:59 PM: Round 2 submission, then a short AI walkthrough." All times IST. Late submissions are not scored.
- Round 2: solo; any AI tools (you explain where and why in the walkthrough); fresh repo after 21 Dec, they read the commit history;
  submit a repo + live link + 3 lines; keep the live link up until 31 Jan (companies open it).
- Walkthrough: after submitting, 15–20 min, one attempt, camera and mic on. Asks how the code is structured, what broke and how you fixed it, where AI helped.
- Scoring: problem understanding; build quality (works on their tests and the live link); AI judgment (where AI helped, where you checked it, where you didn't use it); explanation.
- Fair play: copied or shared code = out.
