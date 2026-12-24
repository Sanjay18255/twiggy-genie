# Twiggy Genie

Order food from any MCP-capable AI assistant, safely. India AI Open 2026, Round 2 (AI Engineer, Build).

Three pieces in one FastAPI service:
1. **Twiggy Commerce API**: restaurants, menus, carts, orders, order-status simulator (seeded from the organisers' dataset).
2. **Twiggy MCP server** at `/mcp`: Streamable HTTP, bearer token per user, the 8 required tools.
3. **Genie**: Twiggy's web agent, which orders through the same `/mcp` endpoint. Open the live link and pick a test account.

Live: https://twiggy-genie-scbs.onrender.com (MCP at `/mcp`)

> Work in progress. Full README (feature status, eval results, AI usage log) lands by 26 Dec.

## Get a test token
```bash
curl -X POST <BASE_URL>/api/eval/token -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# -> {"token":"tw_..."}   use it as: Authorization: Bearer tw_...
```

## MCP tools
`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order` (returns a confirmation id),
`place_order` (requires that id), `track_order`, `cancel_order`. Helpers: `update_cart_item`, `clear_cart`.

## Eval results
All 40 of the organisers' sample intents, run end to end through the chat API on 24 Dec and checked against the raw dataset:

| Metric | Result |
|---|---|
| Task success | 39/40 (98%) |
| Constraint violations (diet, allergen, price, order without a yes) | 0 |
| Average tool calls per intent | 7.2 |
| Reply time, median / 95th percentile | 3.9 s / 9.7 s |
| Average cost per intent | $0.0035 at paid prices ($0 on the free tier) |

The first run scored 35/40. What failed and what changed is in [FAILURE_LOG.md](FAILURE_LOG.md); every request is listed in [eval/RESULTS.md](eval/RESULTS.md).

## Run locally
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # empty DATABASE_URL = local SQLite
.venv/bin/uvicorn app.main:app --port 8000
.venv/bin/python scripts/smoke_mcp.py http://localhost:8000
.venv/bin/python -m pytest -q
```

## Test logins
| Email | Password | Profile |
|---|---|---|
| veg@twiggy.test | twiggy-veg-123 | veg, peanut allergy, Bengaluru, budget ₹500 |
| jain@twiggy.test | twiggy-jain-123 | Jain, gluten-free, Mumbai, budget ₹600 |
| nonveg@twiggy.test | twiggy-nonveg-123 | non-veg, shellfish allergy, Hyderabad, budget ₹800 |

Design decisions: [DECISIONS.md](DECISIONS.md) · Failures and fixes: [FAILURE_LOG.md](FAILURE_LOG.md)
