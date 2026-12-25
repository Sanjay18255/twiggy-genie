"""Genie's code-side behaviour, with a scripted model so no LLM key or quota is needed.
The turns run against the real test server's /mcp."""
import asyncio

import pytest
from google.genai import types

from app import agent
from app.rules import is_no, is_yes, needs_question, read_limits


class FakeLLM:
    """Plays back a list of steps. Each step is text, or a list of (tool, args)."""
    def __init__(self, steps):
        self.steps, self.seen = list(steps), []

    def __call__(self):
        return self

    async def stream(self, system, contents, tools):
        self.seen.append((system, contents, [t["name"] for t in tools]))
        step = self.steps.pop(0)
        if isinstance(step, tuple):  # (half a reply, the full reply from the next model)
            yield ("text", step[0])
            yield ("restart",)
            step = step[1]
        if isinstance(step, str):
            yield ("text", step)
            parts = [types.Part(text=step)]
        else:
            parts = [types.Part(function_call=types.FunctionCall(name=n, args=a)) for n, a in step]
        yield ("final", parts, {"model": "fake", "input_tokens": 1, "output_tokens": 1})


@pytest.fixture
def genie(base_url, new_token):
    from app.db import session_scope
    from app.security import user_for_token

    def make(**profile):
        token = new_token(**profile)
        with session_scope() as s:
            uid = user_for_token(s, token).id

        def say(message, *steps):
            llm = FakeLLM(steps)

            async def go():
                return [e async for e in agent.run_turn(uid, token, message, f"{base_url}/mcp", llm)]
            events = asyncio.run(go())
            return {"events": events, "llm": llm, "text": "".join(e["text"] for e in events if e["type"] == "text"),
                    "tools": [e["name"] for e in events if e["type"] == "tool_call"],
                    "results": [e for e in events if e["type"] == "tool_result"],
                    "orders": [e["order"] for e in events if e["type"] == "order"], "done": events[-1]}
        say.token = token
        return say
    return make


def dish(mcp_call, token, **filters):
    ok, data = mcp_call(token, [("search_restaurants", filters)])[0]
    assert ok
    return next(d for r in data["results"] for d in r["matching_dishes"] if d["allowed_for_you"])


@pytest.mark.parametrize("text,yes", [("yes", 1), ("Yes please!", 1), ("haan", 1), ("ok, go ahead", 1), ("yes but make it two", 0),
                                      ("yes, and add a coke", 0), ("yesterday", 0), ("no", 0), ("is it ok?", 0)])
def test_only_a_plain_yes_counts(text, yes):
    assert is_yes(text) == bool(yes)
    assert is_no("no") and not is_no("no onions please")


def test_vague_requests_get_one_question():
    assert needs_question("something nice", True, False, False)
    assert needs_question("make it two", True, False, False)
    assert needs_question("something nice", True, True, True) is None  # never twice
    assert needs_question("chicken biryani for two", True, False, False) is None


def test_limits_said_in_chat():
    assert read_limits("no peanuts, dairy or egg under 350") == {"allergens": ["dairy", "egg", "peanut"], "diet": None, "max_total": 350}
    assert read_limits("nut free please")["allergens"] == ["peanut", "tree_nut"]
    assert read_limits("jain food within 30 minutes") == {"allergens": [], "diet": "jain", "max_total": None}


def test_order_needs_preview_then_yes(genie, mcp_call):
    g = genie(budget=1500)
    d = dish(mcp_call, g.token, max_price=300)
    r = g(f"order {d['name']}", [("add_to_cart", {"dish_id": d["id"], "quantity": 1})], [("preview_order", {})])
    assert not r["orders"] and r["done"]["awaiting_yes"] and "Reply yes" in r["text"]
    assert "place_order" not in r["llm"].seen[0][2]  # the model never even sees the tool
    r = g("yes")
    assert len(r["orders"]) == 1 and not r["llm"].seen  # placed by code, no model call
    assert not g("yes", "What would you like?")["orders"]  # a second yes can't order again


def test_model_cannot_place_an_order(genie):
    r = genie()("order dosa now", [("place_order", {"confirmation_id": "cf_x"})], "I can't do that.")
    assert not r["orders"] and not r["results"][0]["ok"]


def test_an_edit_cancels_the_waiting_preview(genie, mcp_call):
    g = genie(budget=1500)
    d = dish(mcp_call, g.token, max_price=300)
    g(f"order {d['name']}", [("add_to_cart", {"dish_id": d["id"], "quantity": 1})], [("preview_order", {})])
    r = g("yes but make it two", [("update_cart_item", {"dish_id": d["id"], "quantity": 2})], [("preview_order", {})])
    assert not r["orders"] and f"2 × {d['name']}" in r["text"]
    assert g("yes")["orders"][0]["items"][0]["quantity"] == 2


def test_above_2000_asks_twice(genie, mcp_call):
    g = genie(budget=5000)
    d = dish(mcp_call, g.token)
    qty = 2001 // d["price"] + 1
    g("a lot of food", [("add_to_cart", {"dish_id": d["id"], "quantity": qty})], [("preview_order", {})])
    first = g("yes")
    assert not first["orders"] and first["done"]["awaiting_yes"]
    assert g("yes")["orders"]


def test_allergy_said_in_chat_is_enforced(genie, mcp_call):
    g = genie(diet="nonveg")
    _, data = mcp_call(g.token, [("search_restaurants", {"limit": 10})])[0]
    bad = next(d for r in data["results"] for d in r["matching_dishes"] if "dairy" in d["allergens"])
    r = g(f"order {bad['name']}, no dairy", [("add_to_cart", {"dish_id": bad["id"], "quantity": 1})], "That has dairy.")
    assert not r["results"][0]["ok"] and "dairy" in r["results"][0]["summary"]


def test_price_limit_said_in_chat_is_enforced(genie, mcp_call):
    g = genie(budget=1500)
    d = dish(mcp_call, g.token)
    r = g(f"order {d['name']} under 50", [("add_to_cart", {"dish_id": d["id"], "quantity": 1})], [("preview_order", {})], "Nothing fits.")
    assert not r["results"][1]["ok"] and not r["done"]["awaiting_yes"]


def test_history_and_state_stay_with_their_user(genie, mcp_call):
    a, b = genie(budget=1500), genie(budget=1500)
    d = dish(mcp_call, a.token, max_price=300)
    a(f"order {d['name']}", [("add_to_cart", {"dish_id": d["id"], "quantity": 1})], [("preview_order", {})])
    r = b("yes", "What would you like?")
    assert not r["orders"] and d["name"] not in str(r["llm"].seen)


def test_eta_uses_the_address_point(base_url):
    import httpx
    p = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
    far = httpx.post(f"{base_url}/api/eval/token", json={**p, "lat": 13.10, "lng": 77.75}).json()["token"]
    near = httpx.post(f"{base_url}/api/eval/token", json=p).json()["token"]
    km = [httpx.get(f"{base_url}/api/restaurants/R001/menu", headers={"Authorization": f"Bearer {t}"}).json()["restaurant"]["distance_km"]
          for t in (far, near)]
    assert km[0] != km[1]
    assert httpx.post(f"{base_url}/api/eval/token", json={**p, "lat": 19.0, "lng": 72.8}).status_code == 422


def test_readme_logins_work(base_url):
    import httpx
    from app.seed import TEST_LOGINS
    for email, password, *_ in TEST_LOGINS:
        r = httpx.post(f"{base_url}/api/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200 and r.json()["token"]
    assert httpx.post(f"{base_url}/api/auth/login", json={"email": email, "password": "wrong"}).status_code == 401


def test_uptime_checks_can_use_head(base_url):
    import httpx
    assert httpx.head(f"{base_url}/").status_code == httpx.head(f"{base_url}/healthz").status_code == 200


@pytest.mark.parametrize("text,n", [("order 10 paneer biryanis for the office", 10), ("chicken biryani for two", 2), ("two dosas", 2),
                                    ("something under 300 in 30 minutes", None), ("a dessert under 150", None), ("the first one", None),
                                    ("dinner for 600", None), ("dinner for ₹600", None)])
def test_asked_quantity(text, n):
    from app.rules import asked_quantity
    assert asked_quantity(text) == n


def test_quantity_survives_picking_an_alternative(genie):
    g = genie()
    g("order 10 paneer biryanis", "None here. Kadai Paneer instead?")
    r = g("yes", "ok")
    assert "Quantity they asked for: 10" in r["llm"].seen[0][0]


def test_quantity_does_not_leak_into_the_next_order(genie, mcp_call):
    g = genie(budget=1500)
    d = dish(mcp_call, g.token, max_price=300)
    g(f"order 2 {d['name']}", [("add_to_cart", {"dish_id": d["id"], "quantity": 2})], [("preview_order", {})])
    assert g("yes")["orders"]
    assert "Quantity they asked for" not in g("a dosa please", "ok")["llm"].seen[0][0]


def test_invented_dishes_never_reach_the_user(genie, mcp_call):
    g = genie(budget=1500)
    d = dish(mcp_call, g.token, max_price=300)
    lie = "Try this:\nButter Chicken from Spice Route, ₹9340"
    r = g(f"I want {d['name']}", lie, [("search_restaurants", {"max_price": 300})], f"How about {d['name']} for ₹{d['price']}?")
    assert "9340" not in "".join(e.get("text", "") for e in r["events"])
    assert any(e["type"] == "replace" for e in r["events"]) and r["text"].endswith(f"₹{d['price']}?")
    r = g("something else", lie, lie, lie)
    assert "9340" not in r["text"] and "couldn't find" in r["text"]


def test_limits_last_until_the_order(genie, mcp_call):
    g = genie(budget=1500)
    d = dish(mcp_call, g.token)
    g("a snack under 50, no soy", "Nothing under 50. Dosa instead?")
    r = g("the first one", [("add_to_cart", {"dish_id": d["id"], "quantity": 1})], [("preview_order", {})], "That is above your limit.")
    assert "avoid soy" in r["llm"].seen[0][0] and not r["done"]["awaiting_yes"]
    assert read_limits("any price is fine", {"allergens": ["soy"], "max_total": 50}) == {"allergens": ["soy"], "diet": None, "max_total": None}


def test_last_step_answers_instead_of_searching(genie):
    search = [("search_restaurants", {"query": "zzz"})]
    r = genie()("a unicorn steak", *[search] * (agent.MAX_STEPS - 1), "I couldn't find that.")
    assert r["text"].endswith("I couldn't find that.") and r["llm"].seen[-1][2] == []


def test_half_a_reply_is_replaced_by_the_next_model(genie):
    r = genie()("what do you have?", ("First half,\nthen", "Tell me a cuisine."))
    after = r["events"][[e["type"] for e in r["events"]].index("replace") + 1:]
    assert "".join(e["text"] for e in after if e["type"] == "text") == "Tell me a cuisine."


def test_model_that_never_stops_searching_still_gets_an_answer(genie):
    r = genie()("a unicorn steak", *[[("search_restaurants", {"limit": 3})]] * agent.MAX_STEPS)
    assert len(r["tools"]) == agent.MAX_STEPS - 1
    assert "couldn't find an exact match" in r["text"] and "1. " in r["text"] and "₹" in r["text"]
