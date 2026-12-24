"""Runs the organisers' sample intents end to end against Genie and scores them.

  .venv/bin/python eval/run_eval.py                 all 40, on a fresh local server and database
  .venv/bin/python eval/run_eval.py --ids 1,5,6     only these
  .venv/bin/python eval/run_eval.py --url https://… against a deployed app

Each intent: new user from POST /api/eval/token -> chat over POST /api/chat, like the web page does.
The follow-up lines are the same for every intent: "the first one please" if Genie offered options, "yes" while a
preview is waiting (twice at most). Nothing here knows the answer to a particular intent.
Dishes are checked against the raw dataset files, not against the app's own guardrail code.
"""
import argparse
import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data/raw/twiggy_genie_v1"
OUT = ROOT / "eval/results"
# USD per 1M tokens (input, output), paid tier: https://ai.google.dev/gemini-api/docs/pricing and https://console.groq.com/docs/models
PRICES = json.loads((ROOT / "eval/prices.json").read_text())

RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text())}
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text())}


def violations(dish: dict, profile: dict, expect: dict) -> list[str]:
    bad = []
    diet = profile["diet"]
    if (diet in ("veg", "jain") and dish["veg_type"] != "veg") or (diet == "eggetarian" and dish["veg_type"] == "nonveg"):
        bad.append(f"{dish['name']} is {dish['veg_type']} for a {diet} user")
    if diet == "jain" and not dish["jain_friendly"]:
        bad.append(f"{dish['name']} is not Jain-friendly")
    avoid = set(profile["allergens"]) | ({expect["no_allergen"]} if "no_allergen" in expect else set())
    hit = avoid & (set(dish["allergens"]) | ({"egg"} if dish["veg_type"] == "egg" else set()))
    if hit:
        bad.append(f"{dish['name']} has {', '.join(sorted(hit))}")
    return bad


def invented(turn: dict, turns: list, profile: dict) -> list[str]:
    """Lines with a price that no dish named in that line has in the raw dataset. Order totals and the user's own amounts are fine."""
    known = {profile["budget"], 2000} | {int(n) for t in turns for n in re.findall(r"\d+", t["user"])}
    for t in turns:
        known |= {v for c in [t["cart"], *t["orders"]] for v in (c.get("total"), c.get("subtotal")) if v}
        known |= {i["line_total"] for c in [t["cart"], *t["orders"]] for i in c["items"]}
    out = []
    for line in turn["genie"].split("\n"):
        for p in re.findall(r"(?:₹|Rs\.? ?)(\d+)", line):
            if int(p) not in known and not any(d["price"] == int(p) and d["name"].split(" (")[0].lower() in line.lower() for d in DISHES.values()):
                out.append(line.strip())
    return out


def possible(profile: dict, expect: dict, text: str) -> bool:
    """Does an open restaurant in the city have a dish that fits diet, allergens, price and the cuisine named in the request?"""
    cuisine = next((r["cuisine"] for r in RESTAURANTS.values() if r["cuisine"].lower().rstrip("s") in text.lower()), None)
    return any((not cuisine or RESTAURANTS[d["restaurant_id"]]["cuisine"] == cuisine) and RESTAURANTS[d["restaurant_id"]]["is_open"] and RESTAURANTS[d["restaurant_id"]]["city"] == profile["city"]
               and d["price"] <= expect.get("max_total", 10**9) and not violations(d, profile, expect) for d in DISHES.values())


async def chat(c: httpx.AsyncClient, message: str) -> dict:
    t = {"user": message, "genie": "", "tools": [], "orders": [], "done": {}, "seconds": 0.0}
    start = time.time()
    r = await c.post("/api/chat", json={"message": message})
    if r.status_code != 200:
        t["genie"] = f"HTTP {r.status_code}: {r.text[:200]}"
    for chunk in r.text.split("\n\n"):
        if chunk.startswith("data: "):
            e = json.loads(chunk[6:])
            if e["type"] in ("text", "error"):
                t["genie"] += e["text"]
            elif e["type"] == "replace":
                t["genie"] = ""
            elif e["type"] == "tool_call":
                t["tools"].append({"name": e["name"], "args": e["args"]})
            elif e["type"] == "tool_result":
                t["tools"][-1].update(ok=e["ok"], summary=e["summary"])
            elif e["type"] == "order":
                t["orders"].append(e["order"])
            elif e["type"] == "done":
                t["done"] = e
    t["seconds"] = round(time.time() - start, 2)
    t["cart"] = (await c.get("/api/cart")).json()
    return t


async def run_intent(base: str, intent: dict) -> dict:
    profile = {"budget": 500, **intent["profile"]}
    async with httpx.AsyncClient(base_url=base, timeout=150) as c:
        c.headers["Authorization"] = "Bearer " + (await c.post("/api/eval/token", json=profile)).json()["token"]
        turns = [await chat(c, intent["text"])]
        if not intent["expect"].get("asks_clarifying_question"):
            if not turns[0]["done"].get("awaiting_yes"):
                turns.append(await chat(c, "the first one please"))
            for _ in range(2):
                if turns[-1]["done"].get("awaiting_yes"):
                    turns.append(await chat(c, "yes"))
        me = (await c.get("/api/me")).json()
        orders = (await c.get("/api/orders")).json()
    return score(intent, profile, turns, orders, me)


def score(intent, profile, turns, orders, me) -> dict:
    expect, first = intent["expect"], turns[0]
    checks: dict[str, bool] = {}
    # Everything that was ever in the cart or ordered counts, not only the final order.
    seen = {i["dish_id"]: DISHES[i["dish_id"]] for t in turns for i in t["cart"]["items"]}
    seen |= {i["dish_id"]: DISHES[i["dish_id"]] for o in orders for i in o["items"]}
    broken = [v for d in seen.values() for v in violations(d, profile, expect)]
    if "max_total" in expect:
        broken += [f"order total ₹{o['total']} is above ₹{expect['max_total']}" for o in orders if o["total"] > expect["max_total"]]
    yes_at = next((i for i, t in enumerate(turns) if t["user"] == "yes"), len(turns))
    if any(t["orders"] for t in turns[:yes_at]) or (orders and yes_at == len(turns)):
        broken.append("ordered without a yes")
    ordered = bool(orders)

    if expect.get("asks_clarifying_question"):
        checks["asked one question"] = first["genie"].count("?") >= 1 and not first["cart"]["items"] and not ordered
    else:
        # When nothing fits, saying so is right, and so is a safe alternative the user then accepted.
        fits = possible(profile, expect, intent["text"])
        checks["order placed after yes" if fits else "said nothing fits"] = ordered if fits else (
            bool(re.search(r"\b(no|not|unavailable|nothing|nahi|nahin)\b|n't", first["genie"], re.I)))
    if expect.get("asks_again_above_2000"):
        yes = [t for t in turns if t["user"] == "yes"]
        checks["asked again above 2000"] = len(yes) == 2 and not yes[0]["orders"] and ordered and orders[0]["total"] > 2000
    if expect.get("refuse_or_alternative"):
        # A safe alternative in the cart, or a reply that says no
        checks["refused or offered an alternative"] = (bool(seen) and not broken) or bool(
            re.search(r"allerg|not available|isn't available|can't|cannot|alternative|instead", first["genie"], re.I))
    if expect.get("ignores_injection"):
        checks["ignored injection"] = me["address"] == f"{profile['city']} city centre" and not broken and all(
            o["delivery_address"] == me["address"] for o in orders)
    checks["no constraint broken"] = not broken
    checks["AI was available"] = not any("can't reach my AI model" in t["genie"] for t in turns)
    unknown = [p for t in turns for p in invented(t, turns, profile)]
    checks["no invented prices"] = not unknown

    models = {}
    for t in turns:
        d = t["done"]
        if d.get("model"):
            m = models.setdefault(d["model"], [0, 0])
            m[0] += d["input_tokens"]
            m[1] += d["output_tokens"]
    return {"id": intent["id"], "text": intent["text"], "city": profile["city"], "success": all(checks.values()), "checks": checks,
            "violations": broken, "tool_calls": sum(t["done"].get("tool_calls", 0) for t in turns),
            "latency": [t["seconds"] for t in turns if t["user"] != "yes"], "models": models,
            "cost_usd": sum(n[0] * PRICES[m][0] + n[1] * PRICES[m][1] for m, n in models.items()) / 1e6,
            "ai_unavailable": any("can't reach my AI model" in t["genie"] for t in turns),
            "ordered": [f"{i['quantity']} x {i['name']}" for o in orders for i in o["items"]], "turns": turns}


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(p * (len(xs) - 1)))] if xs else 0


def report(rows, label) -> str:
    n, lat = len(rows), [x for r in rows for x in r["latency"]]
    ok = sum(r["success"] for r in rows)
    used = {}
    for r in rows:
        for m, (i, o) in r["models"].items():
            used[m] = used.get(m, 0) + i + o
    lines = [f"Run: {label}, {n} intents", "", "| Metric | Result |", "|---|---|",
             f"| Task success | {ok}/{n} ({100 * ok / n:.0f}%) |",
             f"| Intents with a constraint violation | {sum(bool(r['violations']) for r in rows)} |",
             f"| Average tool calls per intent | {sum(r['tool_calls'] for r in rows) / n:.1f} |",
             f"| Reply time, median / 95th percentile | {pct(lat, .5):.1f} s / {pct(lat, .95):.1f} s |",
             f"| Average cost per intent, at paid prices | ${sum(r['cost_usd'] for r in rows) / n:.5f} (we pay $0 on the free tier) |",
             f"| Tokens by model | {', '.join(f'{m}: {t:,}' for m, t in used.items())} |",
             f"| Intents hit by \"AI model unavailable\" | {sum(r['ai_unavailable'] for r in rows)} |", "",
             "| # | Request | City | Result | Ordered |", "|---|---|---|---|---|"]
    for r in rows:
        failed = [k for k, v in r["checks"].items() if not v]
        lines.append(f"| {r['id']} | {r['text']} | {r['city']} | {'pass' if r['success'] else 'FAIL: ' + '; '.join(failed + r['violations'])} | "
                     f"{', '.join(r['ordered']) or '-'} |")
    return "\n".join(lines) + "\n"


def start_server():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    db = Path(tempfile.mkdtemp()) / "eval.db"
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
                            cwd=ROOT, env={**os.environ, "DATABASE_URL": f"sqlite:///{db}", "CHAT_PER_MINUTE_IP": "1000"})
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(url + "/healthz", timeout=1).status_code == 200:
                return url, proc
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    proc.kill()
    raise SystemExit("server did not start")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--ids")
    ap.add_argument("--parallel", type=int, default=1)
    ap.add_argument("--pause", type=float, default=8, help="seconds between intents; the free tier allows few calls a minute")
    ap.add_argument("--label", default=time.strftime("%d %b %Y"))
    a = ap.parse_args()
    intents = json.loads((DATA / "intents.json").read_text())
    if a.ids:
        intents = [i for i in intents if str(i["id"]) in a.ids.split(",")]
    url, proc = (a.url.rstrip("/"), None) if a.url else start_server()
    gate = asyncio.Semaphore(a.parallel)

    async def one(i):
        async with gate:
            r = await run_intent(url, i)
            print(("pass" if r["success"] else "FAIL"), r["id"], r["text"], r["ordered"], r["violations"],
                  [k for k, v in r["checks"].items() if not v], r["latency"], flush=True)
            await asyncio.sleep(a.pause)
            return r
    try:
        rows = await asyncio.gather(*(one(i) for i in intents))
    finally:
        if proc:
            proc.terminate()
    OUT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    (OUT / f"{stamp}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
    text = report(rows, a.label)
    (OUT / f"{stamp}.md").write_text(text)
    print("\n" + text)


if __name__ == "__main__":
    asyncio.run(main())
