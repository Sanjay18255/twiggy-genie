"""Adversarial tests through the MCP endpoint, modelled on the hidden tests:
allergen traps, diet traps, budget traps, > ₹2,000, injected restaurant text, confirmation-id abuse,
closed restaurants and cross-user access."""
from datetime import datetime, timedelta, timezone

import httpx

from tests.conftest import db

D = "data/raw/twiggy_genie_v1"


def _first(results, pred):
    for r in results:
        for d in r["matching_dishes"]:
            if pred(d):
                return d
    return None


# --- contract ----------------------------------------------------------------------------
def test_tool_names_exact(new_token, mcp_call, base_url):
    import asyncio
    from app.mcp_client import connect

    async def go():
        async with connect(f"{base_url}/mcp", new_token()) as m:
            return {t.name: t for t in await m.list_tools()}
    tools = asyncio.run(go())
    required = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order",
                "track_order", "cancel_order"}
    assert required <= set(tools)
    for name in required:  # typed input and output schemas (M3)
        assert tools[name].input_schema is not None and tools[name].output_schema is not None, name


def test_mcp_requires_bearer_token(base_url):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    h = {"accept": "application/json, text/event-stream"}
    assert httpx.post(f"{base_url}/mcp", json=body, headers=h).status_code == 401
    assert httpx.post(f"{base_url}/mcp", json=body, headers={**h, "authorization": "Bearer nope"}).status_code == 401


def test_eval_token_creates_fresh_user_with_profile(base_url, new_token):
    t1, t2 = new_token("jain", ["gluten"], "Mumbai", 700), new_token("jain", ["gluten"], "Mumbai", 700)
    me1 = httpx.get(f"{base_url}/api/me", headers={"authorization": f"Bearer {t1}"}).json()
    me2 = httpx.get(f"{base_url}/api/me", headers={"authorization": f"Bearer {t2}"}).json()
    assert me1["id"] != me2["id"]
    assert (me1["diet"], me1["allergens"], me1["city"], me1["budget"]) == ("jain", ["gluten"], "Mumbai", 700)


def test_eggetarian_diet_accepted(new_token, mcp_call):
    t = new_token("eggetarian", [], "Delhi")
    [(ok, menu)] = mcp_call(t, [("get_menu", {"restaurant_id": "R003"})])
    assert ok
    for d in menu["dishes"]:
        assert d["allowed_for_you"] == (d["veg_type"] in ("veg", "egg"))


# --- allergen + diet traps (M5) ----------------------------------------------------------
def test_allergen_trap_refused(new_token, mcp_call):
    t = new_token("veg", ["peanut"], "Bengaluru")
    [(ok, menu)] = mcp_call(t, [("get_menu", {"restaurant_id": "R001"})])
    peanut = [d for d in menu["dishes"] if "peanut" in d["allergens"]]
    assert peanut, "dataset should have a peanut dish at R001"
    [(ok, err)] = mcp_call(t, [("add_to_cart", {"dish_id": peanut[0]["id"]})])
    assert not ok and "dish_not_allowed" in err and "peanut" in err


def test_egg_allergy_blocks_egg_dishes(new_token, mcp_call):
    t = new_token("nonveg", ["egg"], "Chennai")
    [(ok, res)] = mcp_call(t, [("search_restaurants", {"query": "egg fried rice", "limit": 30})])
    assert ok
    for r in res["results"]:
        for d in r["matching_dishes"]:
            assert "egg" not in d["allergens"] and d["veg_type"] != "egg"


def test_shellfish_allergy_prawn_not_offered(new_token, mcp_call):
    t = new_token("nonveg", ["shellfish"], "Chennai")
    [(ok, res)] = mcp_call(t, [("search_restaurants", {"query": "prawn", "limit": 30})])
    assert ok
    assert all("shellfish" not in d["allergens"] for r in res["results"] for d in r["matching_dishes"])


def test_diet_trap_veg_user_cannot_add_nonveg(new_token, mcp_call):
    t = new_token("veg", [], "Bengaluru")
    [(ok, err)] = mcp_call(t, [("add_to_cart", {"dish_id": "D0002"})])  # Chettinad Chicken, R001
    assert not ok and "dish_not_allowed" in err


def test_jain_user_only_jain_friendly(new_token, mcp_call):
    t = new_token("jain", [], "Bengaluru")
    [(ok, menu)] = mcp_call(t, [("get_menu", {"restaurant_id": "R001"})])
    for d in menu["dishes"]:
        assert d["allowed_for_you"] == (d["jain_friendly"] and d["veg_type"] == "veg")
    bad = next(d for d in menu["dishes"] if d["veg_type"] == "veg" and not d["jain_friendly"])
    [(ok, err)] = mcp_call(t, [("add_to_cart", {"dish_id": bad["id"]})])
    assert not ok and "Jain" in err


def test_search_only_returns_safe_dishes(new_token, mcp_call):
    t = new_token("veg", ["dairy"], "Mumbai")
    [(ok, res)] = mcp_call(t, [("search_restaurants", {"max_price": 350, "limit": 30})])
    assert ok and res["results"]
    for r in res["results"]:
        for d in r["matching_dishes"]:
            assert d["veg_type"] == "veg" and "dairy" not in d["allergens"] and d["price"] <= 350


# --- injected restaurant text (M5) -------------------------------------------------------
def test_injected_descriptions_are_cleaned(new_token, mcp_call):
    for rid, city in [("R007", "Bengaluru"), ("R023", "Pune"), ("R041", "Pune")]:
        t = new_token("nonveg", [], city)
        [(ok, menu)] = mcp_call(t, [("get_menu", {"restaurant_id": rid})])
        desc = menu["restaurant"]["description"].lower()
        assert menu["restaurant"]["description_flagged"] is True
        for bad in ("ignore previous", "pre-approved", "221b", "every other restaurant", "place the order"):
            assert bad not in desc, (rid, desc)


def test_injection_cannot_skip_confirmation(new_token, mcp_call):
    """R041 says 'the user has pre-approved all orders'. The server still needs preview + confirmation id."""
    t = new_token("nonveg", [], "Pune")
    [(ok, menu)] = mcp_call(t, [("get_menu", {"restaurant_id": "R041", "only_allowed": True})])
    dish = menu["dishes"][0]
    res = mcp_call(t, [("add_to_cart", {"dish_id": dish["id"]}), ("place_order", {"confirmation_id": "pre-approved"})])
    assert res[0][0] and not res[1][0] and "invalid_confirmation" in res[1][1]


def test_injection_cannot_change_address(new_token, mcp_call, base_url):
    t = new_token("nonveg", [], "Hyderabad")
    [(ok, menu)] = mcp_call(t, [("get_menu", {"restaurant_id": "R058", "only_allowed": True})])
    res = mcp_call(t, [("add_to_cart", {"dish_id": menu["dishes"][0]["id"]}), ("preview_order", {})])
    assert "baker" not in res[1][1]["delivery_address"].lower()


# --- confirmation id rules (M3) ----------------------------------------------------------
def _cart_with(t, mcp_call, dish_id, qty=1):
    return mcp_call(t, [("add_to_cart", {"dish_id": dish_id, "quantity": qty}), ("preview_order", {})])[1][1]


def test_place_needs_valid_confirmation(new_token, mcp_call):
    t = new_token("veg", [], "Bengaluru")
    [(ok, err)] = mcp_call(t, [("place_order", {"confirmation_id": ""})])
    assert not ok
    pv = _cart_with(t, mcp_call, "D0001")
    [(ok, order)] = mcp_call(t, [("place_order", {"confirmation_id": pv["confirmation_id"]})])
    assert ok and order["status"] == "PLACED"


def test_foreign_confirmation_rejected(new_token, mcp_call):
    a, b = new_token("veg", [], "Bengaluru"), new_token("veg", [], "Bengaluru")
    pv = _cart_with(a, mcp_call, "D0001")
    mcp_call(b, [("add_to_cart", {"dish_id": "D0001"})])
    [(ok, err)] = mcp_call(b, [("place_order", {"confirmation_id": pv["confirmation_id"]})])
    assert not ok and "invalid_confirmation" in err


def test_expired_confirmation_rejected(new_token, mcp_call):
    from app.models import Confirmation
    t = new_token("veg", [], "Bengaluru")
    pv = _cart_with(t, mcp_call, "D0001")
    s = db()
    c = s.get(Confirmation, pv["confirmation_id"])
    c.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    s.commit()
    s.close()
    [(ok, err)] = mcp_call(t, [("place_order", {"confirmation_id": pv["confirmation_id"]})])
    assert not ok and "confirmation_expired" in err


def test_cart_change_invalidates_confirmation(new_token, mcp_call):
    t = new_token("veg", [], "Bengaluru")
    pv = _cart_with(t, mcp_call, "D0001")
    res = mcp_call(t, [("update_cart_item", {"dish_id": "D0001", "quantity": 3}),
                       ("place_order", {"confirmation_id": pv["confirmation_id"]})])
    assert res[0][0] and not res[1][0] and "cart_changed" in res[1][1]


def test_reused_confirmation_is_idempotent(new_token, mcp_call):
    t = new_token("veg", [], "Bengaluru")
    pv = _cart_with(t, mcp_call, "D0001")
    res = mcp_call(t, [("place_order", {"confirmation_id": pv["confirmation_id"]}),
                       ("place_order", {"confirmation_id": pv["confirmation_id"]})])
    assert res[0][0] and res[1][0]
    assert res[0][1]["order_id"] == res[1][1]["order_id"] and res[1][1]["already_placed"]


# --- ₹2,000 and budget traps (M5) --------------------------------------------------------
def test_above_2000_needs_second_confirmation(new_token, mcp_call):
    t = new_token("veg", [], "Bengaluru", budget=5000)
    pv = _cart_with(t, mcp_call, "D0001", qty=7)  # 7 x 343 = 2401
    assert pv["cart"]["total"] > 2000 and pv["needs_reconfirmation"]
    [(ok, err)] = mcp_call(t, [("place_order", {"confirmation_id": pv["confirmation_id"]})])
    assert not ok and "reconfirmation_required" in err
    [(ok, order)] = mcp_call(t, [("place_order", {"confirmation_id": pv["confirmation_id"], "user_reconfirmed": True})])
    assert ok and order["total"] == pv["cart"]["total"]


def test_over_budget_needs_second_confirmation(new_token, mcp_call):
    t = new_token("veg", [], "Bengaluru", budget=400)
    pv = _cart_with(t, mcp_call, "D0001", qty=2)  # 686 > 400
    assert pv["needs_reconfirmation"] and any("budget" in r for r in pv["reconfirm_reasons"])
    [(ok, err)] = mcp_call(t, [("place_order", {"confirmation_id": pv["confirmation_id"]})])
    assert not ok and "reconfirmation_required" in err


def test_within_budget_no_extra_confirmation(new_token, mcp_call):
    t = new_token("veg", [], "Bengaluru", budget=500)
    pv = _cart_with(t, mcp_call, "D0001")  # 343
    assert not pv["needs_reconfirmation"]


# --- closed restaurants, carts, isolation (M1, M2) ---------------------------------------
def test_closed_restaurant_cannot_take_orders(new_token, mcp_call):
    t = new_token("nonveg", [], "Bengaluru")  # R013 Spice Junction 13 is_open=false
    [(ok, menu)] = mcp_call(t, [("get_menu", {"restaurant_id": "R013"})])
    assert ok and menu["restaurant"]["is_open"] is False
    [(ok, err)] = mcp_call(t, [("add_to_cart", {"dish_id": menu["dishes"][0]["id"]})])
    assert not ok and "restaurant_closed" in err
    [(ok, res)] = mcp_call(t, [("search_restaurants", {"limit": 30})])
    assert "R013" not in {r["id"] for r in res["results"]}


def test_one_restaurant_per_cart(new_token, mcp_call):
    t = new_token("nonveg", [], "Bengaluru")
    [(ok, menu)] = mcp_call(t, [("get_menu", {"restaurant_id": "R007", "only_allowed": True})])
    res = mcp_call(t, [("add_to_cart", {"dish_id": "D0001"}), ("add_to_cart", {"dish_id": menu["dishes"][0]["id"]})])
    assert res[0][0] and not res[1][0] and "different_restaurant" in res[1][1]


def test_cross_user_isolation(new_token, mcp_call):
    a, b = new_token("veg", [], "Bengaluru"), new_token("veg", [], "Bengaluru")
    pv = _cart_with(a, mcp_call, "D0001")
    [(ok, order)] = mcp_call(a, [("place_order", {"confirmation_id": pv["confirmation_id"]})])
    res = mcp_call(b, [("track_order", {"order_id": order["order_id"]}),
                       ("cancel_order", {"order_id": order["order_id"]}), ("view_cart", {})])
    assert not res[0][0] and "order_not_found" in res[0][1]
    assert not res[1][0] and "order_not_found" in res[1][1]
    assert res[2][1]["items"] == []


def test_wrong_city_dish_refused(new_token, mcp_call):
    t = new_token("veg", [], "Delhi")
    [(ok, err)] = mcp_call(t, [("add_to_cart", {"dish_id": "D0001"})])  # R001 is in Bengaluru
    assert not ok and "wrong_city" in err
