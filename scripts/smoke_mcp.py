"""End-to-end smoke test against a running server (local or live), through a real MCP client.

Usage: python scripts/smoke_mcp.py [BASE_URL]      (default http://localhost:8000)
"""
import asyncio
import sys

import httpx

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__file__)))
from app.mcp_client import connect  # noqa: E402

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")


async def main():
    tok = httpx.post(f"{BASE}/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru",
                                                     "budget": 500}, timeout=60).json()["token"]
    async with connect(f"{BASE}/mcp", tok) as m:
        names = sorted(t.name for t in await m.list_tools())
        print("tools:", names)
        ok, res = await m.call("search_restaurants", {"min_spice": 3, "max_price": 300, "max_eta_minutes": 40})
        print("search ok:", ok, "results:", len(res["results"]) if ok else res)
        dish = res["results"][0]["matching_dishes"][0]
        print("picked:", dish["id"], dish["name"], dish["price"], "ETA", dish["eta_minutes"])
        ok, menu = await m.call("get_menu", {"restaurant_id": "R001"})
        bad = next(d for d in menu["dishes"] if not d["allowed_for_you"])
        ok, err = await m.call("add_to_cart", {"dish_id": bad["id"]})
        print("add unsafe dish refused:", not ok, "|", err[:110])
        ok, cart = await m.call("add_to_cart", {"dish_id": dish["id"], "quantity": 1})
        print("add ok:", ok, "total:", cart["total"])
        ok, err = await m.call("place_order", {"confirmation_id": "cf_fake"})
        print("place without preview refused:", not ok, "|", err[:90])
        ok, pv = await m.call("preview_order")
        print("preview ok:", ok, pv["confirmation_id"][:8] + "…", "needs_reconfirmation:", pv["needs_reconfirmation"])
        ok, order = await m.call("place_order", {"confirmation_id": pv["confirmation_id"]})
        print("placed:", ok, order["order_id"], order["status"])
        ok, again = await m.call("place_order", {"confirmation_id": pv["confirmation_id"]})
        print("retry is idempotent:", ok and again["order_id"] == order["order_id"] and again["already_placed"])
        ok, tr = await m.call("track_order", {"order_id": order["order_id"]})
        print("track:", tr["status"])
        ok, c = await m.call("cancel_order", {"order_id": order["order_id"]})
        print("cancel:", ok, c["status"] if ok else c)


asyncio.run(main())
