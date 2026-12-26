"""Suggestions by time of day (bonus). Rules only, no LLM call: the clock picks the kind of dish, and
catalog.search picks real ones that are open, safe for this user and within their budget."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, User
from app.services import catalog

# (from hour, title, dishes that suit it), IST
MEALS = [
    (5, "Good morning. Breakfast?", ["Idli Sambar", "Masala Dosa", "Rava Upma", "Medu Vada", "Aloo Paratha"]),
    (11, "Good afternoon. Time for lunch?", ["Veg Thali", "Hyderabadi Chicken Biryani", "Dal Makhani", "Veg Dum Biryani", "Millet Khichdi"]),
    (16, "Good evening. Snack time?", ["Bhel Puri", "Pav Bhaji", "Vada Pav", "Dabeli", "Pani Puri", "Sprouts Chaat"]),
    (19, "Good evening. What's for dinner?", ["Butter Chicken", "Paneer Butter Masala", "Kadai Paneer", "Veg Thali", "Jeera Rice"]),
    (23, "Late-night craving?", ["Gulab Jamun", "Chocolate Brownie", "Rasmalai", "Veg Hakka Noodles", "Fruit Custard"]),
]


def meal_at(hour: int) -> tuple[str, list[str]]:
    """The last meal that has started. Before 5 am it is still last night."""
    return next(((title, dishes) for start, title, dishes in reversed(MEALS) if hour >= start), MEALS[-1][1:])


def suggestions(s: Session, user: User, now: datetime | None = None) -> dict:
    title, names = meal_at((now or datetime.now(catalog.IST)).astimezone(catalog.IST).hour)
    found = []

    def add(d, r) -> None:
        found.append({"dish_id": d.id, "dish": d.name, "restaurant": r.name, "price": d.price, "eta_minutes": d.eta_minutes})

    for name in names:
        hits = [(d, r) for r in catalog.search(s, user, query=name, max_price=user.budget, limit=30).results
                for d in r.matching_dishes if name.lower() in d.name.lower()]
        if hits and len(found) < 3:
            add(*max(hits, key=lambda h: (h[0].rating, -h[0].eta_minutes)))
    if len(found) < 3:  # not every city has these dishes: fill up with the best-rated places
        for r in catalog.search(s, user, max_price=user.budget, limit=6).results:
            if len(found) < 3 and r.matching_dishes[0].id not in {f["dish_id"] for f in found}:
                add(r.matching_dishes[0], r)
    return {"title": title, "dishes": found,
            "has_orders": s.scalar(select(Order.id).where(Order.user_id == user.id, Order.cancelled_at.is_(None)).limit(1)) is not None}
