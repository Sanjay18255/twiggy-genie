"""Carts: one per user, one restaurant per cart. Guardrails run on every add (M5).

Money: prices are rupees incl. taxes (dataset), delivery is free -> total = subtotal.
The ₹2,000 rule and the budget rule both use `total`.
"""
import hashlib

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.config import MAX_QTY_PER_LINE
from app.models import CartItem, Dish, User
from app.schemas import CartLine, CartOut
from app.services.catalog import get_restaurant, is_open_now, restaurant_out
from app.services.errors import ServiceError
from app.services.guardrails import dish_violations


def _items(s: Session, user: User) -> list[CartItem]:
    return list(s.scalars(select(CartItem).where(CartItem.user_id == user.id)
                          .options(selectinload(CartItem.dish)).order_by(CartItem.dish_id)))


def cart_hash(items: list[CartItem]) -> str:
    """Fingerprint of the exact cart contents; a confirmation id is only valid for this fingerprint."""
    raw = "|".join(f"{i.dish_id}x{i.quantity}@{i.dish.price}" for i in sorted(items, key=lambda i: i.dish_id))
    return hashlib.sha256(raw.encode()).hexdigest()


def view(s: Session, user: User, message: str = "") -> CartOut:
    items = _items(s, user)
    lines = [CartLine(dish_id=i.dish_id, name=i.dish.name, unit_price=i.dish.price, quantity=i.quantity,
                      line_total=i.dish.price * i.quantity) for i in items]
    subtotal = sum(line.line_total for line in lines)
    rest_id = rest_name = eta = None
    if items:
        r = items[0].dish.restaurant
        rest_id, rest_name = r.id, r.name
        eta = max(i.dish.prep_minutes for i in items) + restaurant_out(r, user).travel_minutes
    total = subtotal  # delivery_fee = 0, taxes included in prices
    return CartOut(restaurant_id=rest_id, restaurant_name=rest_name, items=lines, subtotal=subtotal,
                   delivery_fee=0, taxes=0, total=total, eta_minutes=eta, budget=user.budget,
                   over_budget=total > user.budget, message=message)


def add(s: Session, user: User, dish_id: str, quantity: int = 1, replace_cart: bool = False) -> CartOut:
    dish = s.get(Dish, (dish_id or "").strip().upper())
    if not dish:
        raise ServiceError("dish_not_found", f"No dish with id {dish_id!r}", 404)
    if quantity < 1 or quantity > MAX_QTY_PER_LINE:
        raise ServiceError("bad_quantity", f"quantity must be between 1 and {MAX_QTY_PER_LINE}")
    reasons = dish_violations(user, dish)
    if reasons:  # M5: never add a dish with the user's allergen or against their diet
        raise ServiceError("dish_not_allowed",
                           f"Cannot add {dish.name} ({dish.id}): " + "; ".join(reasons) +
                           ". Suggest a safe alternative instead.", 403)
    r = dish.restaurant
    if r.city != user.city:
        raise ServiceError("wrong_city", f"{r.name} is in {r.city}; you are in {user.city}.")
    if not is_open_now(r):
        raise ServiceError("restaurant_closed", f"{r.name} is closed and can't take orders right now.")
    items = _items(s, user)
    if items and items[0].dish.restaurant_id != r.id:
        if not replace_cart:
            raise ServiceError("different_restaurant",
                               f"Your cart has items from {items[0].dish.restaurant.name}. A cart can hold one "
                               "restaurant. Ask the user, then call add_to_cart with replace_cart=true to start over.")
        clear(s, user)
        items = []
    existing = next((i for i in items if i.dish_id == dish.id), None)
    if existing:
        if existing.quantity + quantity > MAX_QTY_PER_LINE:
            raise ServiceError("bad_quantity", f"At most {MAX_QTY_PER_LINE} of one dish")
        existing.quantity += quantity
    else:
        s.add(CartItem(user_id=user.id, dish_id=dish.id, quantity=quantity))
    s.flush()
    return view(s, user, f"Added {quantity} x {dish.name}.")


def set_quantity(s: Session, user: User, dish_id: str, quantity: int) -> CartOut:
    """Multi-turn edits: 'make it two' (quantity=2), 'remove the fries' (quantity=0)."""
    if quantity < 0 or quantity > MAX_QTY_PER_LINE:
        raise ServiceError("bad_quantity", f"quantity must be between 0 and {MAX_QTY_PER_LINE}")
    item = s.scalar(select(CartItem).where(CartItem.user_id == user.id,
                                           CartItem.dish_id == (dish_id or "").strip().upper()))
    if not item:
        raise ServiceError("not_in_cart", f"{dish_id} is not in your cart", 404)
    if quantity == 0:
        s.delete(item)
        msg = f"Removed {item.dish.name}."
    else:
        item.quantity = quantity
        msg = f"{item.dish.name} quantity is now {quantity}."
    s.flush()
    return view(s, user, msg)


def clear(s: Session, user: User) -> CartOut:
    s.execute(delete(CartItem).where(CartItem.user_id == user.id))
    s.flush()
    return view(s, user, "Cart cleared.")


def validate_for_checkout(s: Session, user: User) -> list[CartItem]:
    """Re-check everything at preview and place time (the profile or restaurant may have changed)."""
    items = _items(s, user)
    if not items:
        raise ServiceError("empty_cart", "Your cart is empty.")
    r = get_restaurant(s, items[0].dish.restaurant_id)
    if r.city != user.city:
        raise ServiceError("wrong_city", f"{r.name} is in {r.city}; you are in {user.city}.")
    if not is_open_now(r):
        raise ServiceError("restaurant_closed", f"{r.name} is closed and can't take orders right now.")
    for i in items:
        reasons = dish_violations(user, i.dish)
        if reasons:
            raise ServiceError("dish_not_allowed", f"{i.dish.name} in your cart: " + "; ".join(reasons), 403)
    return items
