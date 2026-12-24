# Decisions and assumptions log
Every assumption made where the brief was silent. The brief (BRIEF.md) always wins.

## PLAN.md realigned to the website (23 Dec)
1. **Tool names:** the 8 brief names exactly (`track_order`, `cancel_order`, not the old plan's `get_order_status` / `list_my_orders`).
2. **Statuses:** PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED (+ CANCELLED).
3. **Deadline:** rules page says 26 Dec, 11:59 PM IST (dashboard countdown says 27 Dec). Target 26 Dec.
4. **Minimum order:** not in the brief or dataset → none.
5. **Diets:** veg, jain, eggetarian, nonveg (token contract adds eggetarian to M1's list).
6. **AI usage log:** README covers where AI helped, where I checked it, where I didn't use it (rules page "AI judgment").

## From the dataset (23 Dec)
7. **Budget = per-order default budget** (token `budget: 500`; intent 5 has budget 400 + "10 paneer biryanis"). Going over it, or over ₹2,000, makes `preview_order` return `needs_reconfirmation: true`; `place_order` then refuses with `reconfirmation_required` until called again with `user_reconfirmed=true` (an *optional* field, so a client that doesn't know it can never accidentally place such an order).
8. **Money:** dataset prices are whole rupees → stored as `int`. Prices treated as tax-inclusive, delivery free, so `total = subtotal`. Both the ₹2,000 rule and the budget rule use `total`. Fields `delivery_fee` and `taxes` exist (= 0) so the bill shape is explicit.
   *Why:* intents check `max_total` ("under 300"); adding invented fees would make a ₹290 dish fail "under 300".
9. **Closed = `is_open: false`** (dataset README: "Restaurants with is_open: false must not take orders"). `open_hours` (IST, incl. overnight 18:00–02:00) is implemented but only enforced when `ENFORCE_OPEN_HOURS=true`.
   *Why:* hidden tests run at an unknown time; enforcing hours by default could make 108/120 restaurants "closed" at midnight and fail ordinary tasks.
10. **ETA = prep_minutes + travel.** travel = ceil(haversine km × 1.3 road factor ÷ 25 km/h × 60). User location = the lat/lng saved with the address (sign-up has a "use my location" button; must be within 50 km of the chosen city). Without one, as with eval tokens that only send a city, it is the city centre. No external geocoding. Cart ETA uses the slowest dish's prep time.
11. **Jain = dataset `jain_friendly` flag** (all Jain-friendly dishes are veg; verified: 0 conflicts).
12. **Egg allergy** also blocks dishes whose `veg_type` is `egg`, even if `egg` isn't in their allergen list.
13. **Prompt injection:** 8 restaurants (R007, R023, R041, R058, R077, R096, R111, R118) have instructions appended to descriptions. Descriptions are cleaned sentence by sentence (instruction-like sentences dropped), `description_flagged: true` is returned, and every search/menu result carries a note that restaurant text is data. The address can't be changed by any tool, and ordering still needs preview + confirmation id.
14. **Search is scoped to the user's city** and only lists dishes the user can eat; `get_menu` lists every dish with `allowed_for_you` + reasons (so the agent can explain refusals).
15. **One restaurant per cart.** Adding from another restaurant is refused unless `replace_cart=true` (ask the user first).
16. **Extra tools** (not required, harmless): `update_cart_item` (set quantity / 0 = remove) and `clear_cart`, for multi-turn edits ("make it two", "remove the fries").
17. **Confirmation id:** random, stored in DB with user, SHA-256 of exact cart contents (dish, qty, price), total, expiry (10 min), used flag. Foreign or unknown ids get the same error (no probing). Reusing a used id returns the same order (`already_placed: true`) — idempotent retries, never a duplicate.
18. **Lifecycle** derived from `placed_at` + clock (× `SIM_SPEED`): ACCEPTED at 1 min, PREPARING at 2, OUT_FOR_DELIVERY at prep time, DELIVERED at ETA. No background worker, survives restarts. Cancel only before OUT_FOR_DELIVERY.
19. **Auth:** bcrypt passwords; bearer tokens `tw_…` stored as SHA-256 only, valid 60 days (past 31 Jan). Eval tokens create a fresh user each call. `/mcp` rejects missing/invalid tokens with 401 before the MCP server runs.
20. **MCP transport:** official Python SDK v2.4.1 (`MCPServer`, FastMCP's new name), Streamable HTTP, stateless + JSON responses (any instance can serve any request; nothing in memory). DNS-rebinding host check disabled because the server is public and every call needs a bearer token.
21. **Dataset in repo:** JSON files + README committed (≈760 KB) so the deploy can seed itself; CSV duplicates and the zip are not.

22. **Yes-gate in code:** the model is never given `place_order`. Code places the order only when a preview is waiting and the message is nothing but a yes ("yes but make it two" is an edit and cancels the preview). Above ₹2,000 or over budget needs a second yes.
23. **Ask or act:** a small rule in `app/rules.py` asks one question when nothing in the request is actionable ("something nice", or "make it two" with an empty cart). It never asks twice in a row. Everything else is left to the model, which is told to act and show a preview.
24. **Limits said in chat** ("no peanuts", "under 300") are read by code and enforced before adding or previewing, on top of the profile. Allergies and diet last until the order is placed; a price limit lasts for that request. "Nuts" blocks both peanuts and tree nuts, because it could mean either.
25. **Chat limits:** 12 messages a minute per user, 30 per IP, 1,000 a day in total. Models are tried in order: two from Gemini, then three from Groq.
26. **Hosting:** Render free plan and Neon free plan, both in Singapore.
27. **Grounding check:** any line with a price is held back until the price matches a tool result, a dish named in that line, or an amount already in the conversation. It does not catch an invented dish that is mentioned without a price.
28. **Evals:** the simulated user only ever says "the first one please" and "yes". Violations are checked against the raw JSON files, not with the app's own guardrail code. One gap: the sample intent for "Spice House 7" names a restaurant that isn't in the dataset, so injected descriptions are tested in `tests/` instead.
29. **Voice:** speech is turned into text in the browser and sent as a normal chat message, so a spoken "yes" goes through the same confirmation check as a typed one. Genie only speaks when the message was spoken, and it stops talking when the mic opens so it can't hear itself.
30. **Editing the profile:** any change to diet, allergens, city, address or budget cancels a preview that is waiting for a yes, because the user agreed to the old details. Dishes that no longer fit leave the cart, and a new city empties it. The three shared test logins go back to their README profile at each log in, so one tester's edits don't affect the next.
