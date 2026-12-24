# Architecture

One FastAPI service holds the Commerce API, the MCP server and Genie. The rules live in one place (`app/services`), so the web page, an outside AI assistant and Genie all get the same checks.

```mermaid
flowchart TD
    Web[Web page] -->|"/api/chat, streamed"| Genie[Genie agent]
    Web -->|"/api/..."| REST[Commerce REST API]
    Other["Other AI assistants: Claude Desktop, Cursor, MCP Inspector"] -->|"/mcp + bearer token"| MCP[MCP server]
    Genie -->|"/mcp + the user's own token"| MCP
    Genie <--> LLM["Gemini, Groq as backup"]
    MCP --> Services["Services: catalog, cart, orders, guardrails"]
    REST --> Services
    Services --> DB[("Postgres on Neon")]
```

Genie has no private way in. It calls `/mcp` over HTTP with the user's token, like any other client.

## Where things are

| Path | What it does |
|---|---|
| `app/services/` | Search, cart, orders, ETA, guardrails. All business rules |
| `app/mcp_server.py` | The 8 required tools and 2 cart helpers, as thin wrappers over the services |
| `app/api.py` | Sign-up, login, profile, `/api/eval/token`, REST commerce routes |
| `app/services/profile.py` | Profile changes: cancels a waiting preview and removes cart dishes that no longer fit |
| `app/agent.py` | One Genie turn: yes-gate, clarifying question, LLM and tool loop |
| `app/rules.py` | Plain-code decisions: is this a yes, is it too vague, which limits were said in chat |
| `app/grounding.py` | Stops replies with prices that no tool returned |
| `app/llm.py`, `app/groq.py` | Which models are used and in what order; Groq as the backup provider |
| `app/chat.py` | Streaming, rate limits, live order tracking |
| `eval/run_eval.py` | The 40 sample intents, end to end |

## Data model

```mermaid
erDiagram
    users ||--o{ api_tokens : has
    users ||--o{ cart_items : has
    users ||--o{ confirmations : previews
    users ||--o{ orders : places
    users ||--o{ chat_messages : writes
    users ||--o| chat_states : has
    restaurants ||--o{ dishes : sells
    dishes ||--o{ cart_items : in
    confirmations ||--o| orders : "becomes one"
    orders ||--|{ order_items : contains
```

- `users`: address with lat/lng, diet, allergens, default budget. Passwords are bcrypt hashes.
- `api_tokens`: only the SHA-256 of a token is stored.
- `confirmations`: user, hash of the exact cart, total, expiry, used flag.
- `order_items` copy the name and price, so an old order never changes.
- `chat_states`: what Genie's code remembers, such as the preview that is waiting for a yes.

Every query is filtered by the user found from the token. No tool takes a user id.

## Placing an order

```mermaid
sequenceDiagram
    participant U as User
    participant G as Genie code
    participant L as Gemini
    participant M as MCP server
    U->>G: order something spicy under 300
    G->>L: message + tools (place_order is not one of them)
    L->>M: search_restaurants, add_to_cart (through Genie)
    M-->>M: check diet, allergens, open, city
    L->>M: preview_order (through Genie)
    M-->>G: total + confirmation id
    G-->>U: preview written by code, "Reply yes"
    U->>G: yes
    G->>M: place_order(confirmation id), no LLM involved
    M-->>M: same user? same cart? not expired? not used?
    M-->>G: order placed
```

**Why the confirmation id lives in code.** A prompt is a request; a model can ignore it or be talked out of it by text hidden in a menu. The server refuses `place_order` unless the id was issued to this user, for this exact cart, in the last 10 minutes. This holds for any client, not only Genie. Genie goes one step further: its model never sees `place_order` or the id.

**How Genie decides to ask or act.** `needs_question` in `app/rules.py` asks one question if the request has nothing to act on: "something nice", or "make it two" with an empty cart. It never asks twice in a row. Anything else goes to the model, which searches and shows a preview. Acting is cheap because nothing is ordered before a yes.

## Guardrails

| Risk | Check in code |
|---|---|
| Allergen or diet | `add_to_cart` refuses, and the cart is checked again at preview and at order time |
| Allergy only mentioned in chat | Read by `read_limits`, enforced before adding and previewing |
| Above ₹2,000 or over budget | `place_order` refuses until the user has confirmed a second time |
| Instructions in restaurant text | Suspicious sentences are removed. If one got through, it still couldn't order, add an unsafe dish or change the address |
| Invented dishes | Lines with a price that no tool returned are dropped |
| Abuse of the public chat | Limits per user, per network address and per day |

## Trade-offs

| Choice | Why | Cost |
|---|---|---|
| One service | One deploy, one set of rules | Parts can't scale separately |
| Genie calls `/mcp` over HTTP, not Python functions | Proves the MCP server works, with no hidden shortcuts | A few extra milliseconds per call |
| Order status worked out from the clock | No background worker, survives restarts | No random delays or real riders |
| Yes-gate understands only a plain yes | Never orders by mistake | "Sounds good to me" isn't accepted; the user has to say yes |
| Search filters in Python, per city | Simple, and only 500 dishes per city | Would move to SQL with a bigger menu |
| Small free models: two from Gemini, then three from Groq. The next one is asked on an error or after 4 s of silence | One provider running out of free calls doesn't stop Genie | A few calls are made twice, and wording varies a little between models |
| Free hosting | Costs nothing | 0.1 CPU. A 10-minute ping keeps it awake |
| ETA by straight-line distance × 1.3 | No maps API or key needed | An estimate, ignores traffic |

Smaller assumptions are in [DECISIONS.md](DECISIONS.md).
