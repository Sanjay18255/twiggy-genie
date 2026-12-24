"""Genie's decisions that are plain code, so they behave the same every time and can be tested without an LLM.

- is_yes / is_no: is this message a clear go-ahead (or a refusal) for the preview on screen?
- needs_question: is the request too vague to act on?
- read_limits: allergies, diet and price limits the user mentions in chat, on top of their profile.
"""
import re

from app.services.guardrails import ALLERGEN_ALIASES, KNOWN_ALLERGENS, NUT_WORDS, normalise_allergens

_YES_WORD = (r"(?:yes+|yep|yeah|yup|sure|ok(?:ay)?|confirm(?:ed)?|go ahead|place (?:it|the order|my order|order)|order it|"
             r"do it|proceed|haa?n(?: ji)?|ji haa?n|theek hai|thik hai|kar do|order kar do|avunu|sare)")
_YES_RE = re.compile(rf"^{_YES_WORD}(?:[\s,.!]+(?:{_YES_WORD}|please|pls|now|thanks|thank you|again|i confirm))*[\s.!]*$", re.I)
_NO_RE = re.compile(r"^(?:no+|nope|nah|nahi|cancel(?: it| that)?|stop|don'?t(?: order| place)?(?: it)?|not now|wait)[\s.!]*$", re.I)


def is_yes(text: str) -> bool:
    """Only a message that is nothing but a yes. 'yes but make it two' is an edit, not a yes."""
    return bool(_YES_RE.match(text.strip()))


def is_no(text: str) -> bool:
    return bool(_NO_RE.match(text.strip()))


_EDIT_RE = re.compile(r"\b(make it|make that|change it|swap|replace|remove|instead|add (?:one|two|another|more)|same again)\b", re.I)
_FILLER = set("""a an the i im i'm me my we us you want wanna would like get give order something anything some food nice good
tasty yummy best great to eat please pls hungry am for now today tonight lunch dinner breakfast snack meal have can could
need find show suggest recommend whatever just really very feel feeling of it and hi hello hey genie kuch khana accha
mujhe chahiye""".split())


def needs_question(text: str, cart_empty: bool, has_history: bool, already_asked: bool) -> str | None:
    """Returns the one clarifying question to ask, or None to act. Never asks twice in a row."""
    if already_asked:
        return None
    if cart_empty and not has_history and _EDIT_RE.search(text):
        return "Your cart is empty right now, so I'm not sure what to change. Which dish would you like, and how many?"
    words = re.findall(r"[\w']+", text.lower())
    if cart_empty and not has_history and all(w in _FILLER for w in words):
        return "Happy to help! What are you in the mood for: a cuisine or dish (like biryani, dosa or Chinese), and any price limit?"
    return None


_NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_QTY_RE = re.compile(r"(?<![\d₹.])(?<!under )(?<!below )(?<!within )(?<!rs )\b(\d{1,2}|" + "|".join(_NUMBERS) + r")\s+"
                     r"(?!min|hour|km|rs|rupee|star|please|or\b|and\b|to\b)[a-z]{3,}", re.I)
_FOR_RE = re.compile(r"\bfor (\d{1,2}|" + "|".join(_NUMBERS) + r")\b(?!\s*(?:rs|rupee|₹))", re.I)


def asked_quantity(text: str) -> int | None:
    """'10 paneer biryanis' -> 10, 'biryani for two' -> 2. None if no quantity was said."""
    m = _QTY_RE.search(text) or _FOR_RE.search(text)
    if not m:
        return None
    n = m.group(1).lower()
    return _NUMBERS.get(n) or int(n) or None


_NAMES = sorted(set(ALLERGEN_ALIASES) | NUT_WORDS | {a.replace("_", " ") for a in KNOWN_ALLERGENS}, key=len, reverse=True)
_NAME = "(" + "|".join(re.escape(n) for n in _NAMES) + ")"
# "no peanuts, dairy or egg": the cue plus every allergen listed straight after it
_AVOID_RE = re.compile(rf"\b(?:no|without|avoid|skip|allergic to|allergy to|can'?t (?:eat|have))\s+(?:any\s+)?"
                       rf"({_NAME}(?:\s*(?:,|and|or|&|/)\s*(?:or\s+|and\s+|no\s+)?{_NAME})*)\b", re.I)
_FREE_RE = re.compile(rf"\b{_NAME}[\s-]*(?:free|allergy)\b", re.I)
_PRICE_RE = re.compile(r"\b(?:under|below|within|less than|max(?:imum)?|upto|up to|at most)\s*(?:rs\.?|inr|₹)?\s*(\d{2,6})\b(?!\s*(?:min|minute|km))", re.I)


def read_limits(text: str, current: dict | None = None) -> dict:
    out = {"allergens": [], "diet": None, "max_total": None, **(current or {})}
    found = [m.group(1) for m in _FREE_RE.finditer(text)]
    for m in _AVOID_RE.finditer(text):
        found += re.findall(rf"\b{_NAME}\b", m.group(1), re.I)
    out["allergens"] = sorted(set(out["allergens"]) | set(normalise_allergens(found)))
    if re.search(r"\bjain\b", text, re.I):
        out["diet"] = "jain"
    elif re.search(r"\b(?:i'?m|i am|we are|pure)\s+(?:a\s+)?(?:pure\s+)?veg(?:etarian)?\b|\bvegetarian\b", text, re.I) \
            and not re.search(r"non[\s-]?veg|\bnot\s+(?:a\s+)?veg", text, re.I):
        out["diet"] = out["diet"] or "veg"
    if re.search(r"\bany price|no (?:price )?limit|go (?:above|over)|higher (?:price|budget)", text, re.I):
        out["max_total"] = None
    price = _PRICE_RE.search(text)
    if price:
        out["max_total"] = int(price.group(1))
    return out
