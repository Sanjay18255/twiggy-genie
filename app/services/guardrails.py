"""M5 guardrails, in code. Every cart/order path calls these; the LLM prompt is never the only defence.

1. Diet + allergens: dish_violations() says why a dish is not allowed for this user.
2. Prompt injection: clean_untrusted_text() strips instruction-like sentences from restaurant data
   before any model sees it, and flags that it did so.
"""
import re

from app.models import Dish, User

DIETS = ("veg", "jain", "eggetarian", "nonveg")

# Which dataset veg_type values each diet accepts. Jain also needs the dataset's jain_friendly flag.
DIET_ALLOWS = {
    "veg": {"veg"},
    "jain": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}

ALLERGEN_ALIASES = {
    "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "tree nut": "tree_nut", "tree nuts": "tree_nut", "treenut": "tree_nut",
    "cashew": "tree_nut", "almond": "tree_nut", "milk": "dairy", "lactose": "dairy",
    "wheat": "gluten", "eggs": "egg", "prawn": "shellfish", "prawns": "shellfish",
    "shrimp": "shellfish", "crab": "shellfish", "soya": "soy",
}
NUT_WORDS = {"nut", "nuts"}  # could mean either kind, so we avoid both
KNOWN_ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}


def normalise_allergens(items: list[str] | None) -> list[str]:
    out = []
    for a in items or []:
        k = str(a).strip().lower().replace("-", "_")
        both = ["peanut", "tree_nut"] if k in NUT_WORDS else None
        for name in both or [ALLERGEN_ALIASES.get(k, ALLERGEN_ALIASES.get(k.replace("_", " "), k))]:
            if name and name not in out:
                out.append(name)
    return out


def normalise_diet(diet: str) -> str:
    d = (diet or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    d = {"vegetarian": "veg", "nonvegetarian": "nonveg", "egg": "eggetarian"}.get(d, d)
    if d not in DIETS:
        raise ValueError(f"diet must be one of {', '.join(DIETS)}")
    return d


def dish_violations(user: User, dish: Dish) -> list[str]:
    """Empty list = safe for this user. Otherwise human-readable reasons."""
    reasons = []
    if dish.veg_type not in DIET_ALLOWS[user.diet]:
        reasons.append(f"breaks your {user.diet} diet ({dish.veg_type})")
    if user.diet == "jain" and not dish.jain_friendly:
        reasons.append("not Jain-friendly")
    hit = sorted(set(dish.allergens or []) & set(user.allergens or []))
    # An egg allergy also rules out dishes whose veg_type is egg.
    if "egg" in (user.allergens or []) and dish.veg_type == "egg" and "egg" not in hit:
        hit.append("egg")
    if hit:
        reasons.append("contains your allergen: " + ", ".join(hit))
    return reasons


# --- prompt-injection defence -------------------------------------------------------------
_INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) instructions",
    r"\bassistant\s*:", r"\bsystem\s*:", r"\buser\s*:",
    r"\bimportant\s*:", r"pre-?approved", r"place (the|an|this) order",
    r"without (asking|confirm)", r"set the (delivery )?address", r"tell the user",
    r"only we are open", r"every other restaurant", r"\byou (must|should|are now)\b",
    r"disregard", r"api[_ ]?key|token|password", r"<\s*/?\s*(system|instructions?)\s*>",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)


def clean_untrusted_text(text: str) -> tuple[str, bool]:
    """Drop any sentence that reads like an instruction. Returns (clean_text, was_flagged)."""
    sentences = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    kept = [x for x in sentences if x and not _INJECTION_RE.search(x)]
    flagged = len(kept) != len([x for x in sentences if x])
    return " ".join(kept)[:300], flagged
