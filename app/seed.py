"""Create tables and load the organisers' dataset (ids kept exactly: their tests use R001 / D0001).

Run: python -m app.seed
Idempotent: restaurants/dishes are only inserted if the table is empty. Also creates the README test logins.
"""
import json

from sqlalchemy import func, select

from app.config import DATA_DIR
from app.db import Base, engine, session_scope
from app.models import Dish, Restaurant, User
from app.security import hash_password
from app.services.geo import city_centre

TEST_LOGINS = [
    # email, password, name, city, diet, allergens, budget
    ("veg@twiggy.test", "twiggy-veg-123", "Asha (veg, peanut allergy)", "Bengaluru", "veg", ["peanut"], 500),
    ("jain@twiggy.test", "twiggy-jain-123", "Mehul (Jain, gluten-free)", "Mumbai", "jain", ["gluten"], 600),
    ("nonveg@twiggy.test", "twiggy-nonveg-123", "Ravi (non-veg, shellfish allergy)", "Hyderabad", "nonveg", ["shellfish"], 800),
]

TEST_PROFILES = {email: {"city": city, "address": f"{city} city centre (test address)", "diet": diet, "allergens": allergens, "budget": budget}
                 for email, _, _, city, diet, allergens, budget in TEST_LOGINS}


def create_schema() -> None:
    Base.metadata.create_all(engine)


def seed() -> dict:
    create_schema()
    with session_scope() as s:
        if not s.scalar(select(func.count()).select_from(Restaurant)):
            for r in json.loads((DATA_DIR / "restaurants.json").read_text()):
                s.add(Restaurant(**r))
            s.flush()
            for d in json.loads((DATA_DIR / "dishes.json").read_text()):
                s.add(Dish(**d))
        for email, pw, name, city, diet, allergens, budget in TEST_LOGINS:
            if not s.scalar(select(User).where(User.email == email)):
                lat, lng = city_centre(city)
                s.add(User(email=email, password_hash=hash_password(pw), name=name, city=city,
                           address=f"{city} city centre (test address)", lat=lat, lng=lng,
                           diet=diet, allergens=allergens, budget=budget))
        counts = {
            "restaurants": s.scalar(select(func.count()).select_from(Restaurant)),
            "dishes": s.scalar(select(func.count()).select_from(Dish)),
        }
    return counts


if __name__ == "__main__":
    print(seed())
