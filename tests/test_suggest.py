from datetime import datetime

import httpx
import pytest

from app.services.catalog import IST
from app.services.suggest import meal_at, suggestions


@pytest.mark.parametrize("hour, word", [(4, "Late"), (5, "Breakfast"), (12, "lunch"), (17, "Snack"), (20, "dinner"), (23, "Late")])
def test_meal_follows_the_clock(hour, word):
    assert word in meal_at(hour)[0]


@pytest.mark.parametrize("hour", [8, 13, 17, 21, 1])
def test_suggestions_can_always_be_ordered(new_token, mcp_call, hour):
    from app.db import session_scope
    from app.security import user_for_token
    tok = new_token(diet="jain", allergens=["gluten", "dairy"], city="Mumbai", budget=400)
    with session_scope() as s:
        dishes = suggestions(s, user_for_token(s, tok), datetime(2026, 12, 26, hour, tzinfo=IST))["dishes"]
    assert all(d["price"] <= 400 for d in dishes)
    assert 1 <= len(dishes) <= 3
    for d in dishes:
        ok, data = mcp_call(tok, [("add_to_cart", {"dish_id": d["dish_id"], "replace_cart": True})])[0]
        assert ok, data


def test_suggestions_need_a_login(base_url, new_token):
    assert httpx.get(f"{base_url}/api/suggestions").status_code == 401
    r = httpx.get(f"{base_url}/api/suggestions", headers={"authorization": f"Bearer {new_token()}"}).json()
    assert r["dishes"] and r["has_orders"] is False


@pytest.mark.parametrize("city", ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"])
def test_every_city_gets_suggestions(new_token, city):
    from app.db import session_scope
    from app.security import user_for_token
    tok = new_token(city=city, budget=600)
    with session_scope() as s:
        u = user_for_token(s, tok)
        assert all(len(suggestions(s, u, datetime(2026, 12, 26, h, tzinfo=IST))["dishes"]) == 3 for h in (8, 13, 17, 21, 1))
