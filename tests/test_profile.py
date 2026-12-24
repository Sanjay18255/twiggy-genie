"""Editing the profile must never let an old "yes" place an order that no longer matches it."""
import httpx
import pytest


def patch(base_url, tok, **body):
    return httpx.patch(f"{base_url}/api/me", json=body, headers={"authorization": f"Bearer {tok}"})


def cart_with_preview(mcp_call, tok, want=lambda d: True):
    ok, found = mcp_call(tok, [("search_restaurants", {"limit": 20})])[0]
    dish = next(d for r in found["results"] for d in r["matching_dishes"] if d["allowed_for_you"] and want(d))
    (ok1, _), (ok2, pv) = mcp_call(tok, [("add_to_cart", {"dish_id": dish["id"]}), ("preview_order", {})])
    assert ok1 and ok2
    return dish, pv["confirmation_id"]


@pytest.mark.parametrize("change", [{"address": "221B New Street"}, {"budget": 1}])
def test_change_after_preview_needs_a_new_yes(base_url, new_token, mcp_call, change):
    tok = new_token()
    _, cid = cart_with_preview(mcp_call, tok)
    assert patch(base_url, tok, **change).json()["removed_from_cart"] == []
    ok, msg = mcp_call(tok, [("place_order", {"confirmation_id": cid})])[0]
    assert not ok and "invalid_confirmation" in str(msg)


def test_saving_without_changes_keeps_the_preview(base_url, new_token, mcp_call):
    tok = new_token()
    _, cid = cart_with_preview(mcp_call, tok)
    me = httpx.get(f"{base_url}/api/me", headers={"authorization": f"Bearer {tok}"}).json()
    assert patch(base_url, tok, **{k: me[k] for k in ("city", "diet", "address", "allergens", "budget")}).status_code == 200
    assert mcp_call(tok, [("place_order", {"confirmation_id": cid})])[0][0]


def test_new_allergy_removes_the_dish(base_url, new_token, mcp_call):
    tok = new_token(budget=2000)
    dish, cid = cart_with_preview(mcp_call, tok, lambda d: d["allergens"])
    assert patch(base_url, tok, allergens=dish["allergens"]).json()["removed_from_cart"] == [dish["name"]]
    (_, cart), (placed, _) = mcp_call(tok, [("view_cart", {}), ("place_order", {"confirmation_id": cid})])
    assert cart["items"] == [] and not placed


def test_new_city_empties_the_cart_and_moves_the_address(base_url, new_token, mcp_call):
    tok = new_token()
    dish, _ = cart_with_preview(mcp_call, tok)
    p = patch(base_url, tok, city="Mumbai").json()
    assert (p["city"], p["address"], p["removed_from_cart"]) == ("Mumbai", "Mumbai city centre", [dish["name"]])
    assert p["lat"] == pytest.approx(19.076)
    assert patch(base_url, tok, city="Paris").status_code == 422


def test_shared_logins_start_from_the_readme_profile(base_url):
    def login():
        return httpx.post(f"{base_url}/api/auth/login", json={"email": "veg@twiggy.test", "password": "twiggy-veg-123"}).json()
    assert patch(base_url, login()["token"], diet="nonveg", allergens=[], budget=9000).json()["diet"] == "nonveg"
    p = login()["profile"]
    assert (p["diet"], p["allergens"], p["budget"], p["shared_test_account"]) == ("veg", ["peanut"], 500, True)
