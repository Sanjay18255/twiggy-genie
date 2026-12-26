# Twiggy Genie

Order food by chatting, from Twiggy's own web page or from any AI assistant that speaks MCP. It respects your diet, allergies and budget, and never orders before you say yes.

India AI Open 2026, Round 2 (AI Engineer, Build).

- **Live app:** https://twiggy-genie-scbs.onrender.com (pick a test account and type "Order something spicy under 300")
- **MCP server:** https://twiggy-genie-scbs.onrender.com/mcp
- **How it works:** [ARCHITECTURE.md](ARCHITECTURE.md)

## Test logins
| Email | Password | Profile |
|---|---|---|
| veg@twiggy.test | twiggy-veg-123 | veg, peanut allergy, Bengaluru, budget ₹500 |
| jain@twiggy.test | twiggy-jain-123 | Jain, gluten-free, Mumbai, budget ₹600 |
| nonveg@twiggy.test | twiggy-nonveg-123 | non-veg, shellfish allergy, Hyderabad, budget ₹800 |

These accounts are shared, so you may see someone else's chat. For a clean start, press **New chat** or create your own account.

## Get a test token
```bash
curl -X POST https://twiggy-genie-scbs.onrender.com/api/eval/token -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# -> {"token":"tw_..."}
```
Each call creates a new user with that profile. Send the token as `Authorization: Bearer tw_...`. It works for 60 days.

## Connect an MCP client
Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order` (returns a confirmation id), `place_order` (needs that id), `track_order`, `cancel_order`. Helpers: `update_cart_item`, `clear_cart`.

MCP Inspector (tested against the live server):
```bash
npx @modelcontextprotocol/inspector --cli https://twiggy-genie-scbs.onrender.com/mcp --transport http \
  --header "Authorization: Bearer tw_..." --method tools/list
```
Clients that take a JSON config, such as Cursor:
```json
{"mcpServers": {"twiggy": {"url": "https://twiggy-genie-scbs.onrender.com/mcp", "headers": {"Authorization": "Bearer tw_..."}}}}
```

## Feature status
| Feature | Status |
|---|---|
| M1 Auth and profile | Done. The profile is set at sign-up and can be changed with Edit profile. The shared test logins go back to the profile above at each log in |
| M2 Commerce API | Done |
| M3 MCP server | Done, tested with MCP Inspector |
| M4 Genie agent | Done |
| M5 Guardrails in code | Done |
| M6 Evals | Done, all 40 intents |
| G1 Streaming and tool trace | Done. Lines with a price appear once they have been checked |
| G2 Preference memory | Genie is told the user's three most-ordered dishes, and a new chat offers "Order my usual" |
| G3 Live order tracking | Done, over SSE. Each status change appears in the chat and in the order panel |
| Bonus: Hinglish | Works in chat. No separate eval for it |
| Bonus: voice ordering | Tap the mic and speak; Genie reads its reply aloud. Uses the browser's own speech features, so the mic button only shows in browsers that have them, such as Chrome. Tested with simulated speech |
| Bonus: suggestions by time of day | A new chat opens with dishes for breakfast, lunch, snacks, dinner or late night, picked from what is open, safe for the user and within budget. No weather |
| Bonus: group orders | Not built |

## Eval results
All 40 of the organisers' sample intents, run end to end through the chat API on 25 Dec and checked against the raw dataset:

| Metric | Result |
|---|---|
| Task success | 37/40 (92%) |
| Constraint violations (diet, allergen, price, order without a yes) | 0 |
| Average tool calls per intent | 7.2 |
| Reply time, median / 95th percentile | 4.6 s / 14.5 s |
| Average cost per intent | $0.0035 at paid prices ($0 on the free tier) |

Two failures had one cause: the main model stopped in the middle of a reply, and Genie gave up instead of asking the backup. In the third, nothing in the dataset fitted, but the model kept searching and never said so. Both causes are fixed and those three intents pass when run on their own; the full set has not been rerun since.
Earlier full runs scored 35/40, 39/40 and 38/40. What failed and what changed is in [FAILURE_LOG.md](FAILURE_LOG.md); every request is listed in [eval/RESULTS.md](eval/RESULTS.md).

## Run locally
Needs Python 3.13.
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # add GEMINI_API_KEY (GROQ_API_KEY is optional); an empty DATABASE_URL means local SQLite
.venv/bin/uvicorn app.main:app --port 8000
```
The first start creates the tables and loads the dataset. Then open http://localhost:8000.

```bash
.venv/bin/python -m pytest -q                                   # tests, no API key needed
.venv/bin/python scripts/smoke_mcp.py http://localhost:8000     # one full order over MCP
.venv/bin/python eval/run_eval.py --pause 15                    # evals, needs GEMINI_API_KEY
```

## AI usage log
| Where | How AI was used |
|---|---|
| Building | Claude Code wrote most of the code, tests and documents, working from the brief and a plan I approved |
| In the product | Gemini (or Groq's models as backup) understands requests, searches and picks dishes |

**How the AI's work was checked**
- Automated tests run a real server and call it over HTTP and MCP.
- The evals check orders against the organisers' raw files, not against the app's own code.
- The live app was used by hand. Clicking through it is how the broken test logins were found, after all the tests had passed.
- Every failure is written down with its cause in [FAILURE_LOG.md](FAILURE_LOG.md).

**Where AI is deliberately not used**
- Checking allergens, diet, budget and confirmation ids.
- Deciding whether a message is a yes, placing the order, and writing the order preview.
- Deciding when to ask a clarifying question.
- Scoring the evals.

## Known limits
- Genie runs on free AI tiers: 500 calls a day for each of two Gemini models, then 100 a day for each of three Groq models as backup. One chat reply takes about 4 calls, so that is roughly 300 replies a day. The MCP server and REST API don't use an LLM and have no such limit.
- There is no payment step. The brief doesn't ask for one, and the page says that no payment is taken.
- Chats go to Google or Groq. Google may use free-tier chats to improve its products, so don't type private details. With voice, the browser may send your audio to its own speech service (Chrome uses Google's).
- Prices include tax and delivery is free, because the dataset has no fees.
- Opening hours are shown but not enforced by default; the dataset's `is_open` flag is. See [DECISIONS.md](DECISIONS.md).
