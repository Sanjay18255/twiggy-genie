"""Checkout and the order lifecycle.

preview_order -> confirmation id (stored in the DB: user, cart fingerprint, total, expiry, single use)
place_order   -> only with a valid id. The check is code, so no prompt or injected text can skip it (M3).

Lifecycle PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED is computed from placed_at and the
clock (scaled by SIM_SPEED), so it keeps moving across restarts and needs no background worker.
"""
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import CONFIRMATION_TTL_MINUTES, HIGH_VALUE_LIMIT, SIM_SPEED
from app.models import Confirmation, Order, OrderItem, User
from app.schemas import CancelOut, CartLine, OrderOut, PreviewOut
from app.services import cart as cart_svc
from app.services.catalog import restaurant_out
from app.services.errors import ServiceError

STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE = {"PLACED", "ACCEPTED", "PREPARING"}


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def now() -> datetime:
    return datetime.now(timezone.utc)


def preview(s: Session, user: User) -> PreviewOut:
    items = cart_svc.validate_for_checkout(s, user)
    cart = cart_svc.view(s, user)
    reasons = []
    if cart.total > HIGH_VALUE_LIMIT:
        reasons.append(f"total ₹{cart.total} is above ₹{HIGH_VALUE_LIMIT}")
    if cart.total > user.budget:
        reasons.append(f"total ₹{cart.total} is above your budget of ₹{user.budget}")
    conf = Confirmation(id="cf_" + secrets.token_urlsafe(16), user_id=user.id, cart_hash=cart_svc.cart_hash(items),
                        total=cart.total, needs_reconfirm=bool(reasons), reconfirm_reasons=reasons,
                        expires_at=now() + timedelta(minutes=CONFIRMATION_TTL_MINUTES))
    s.add(conf)
    s.flush()
    if reasons:
        instr = ("Show this preview and tell the user: " + "; ".join(reasons) + ". Ask them to confirm again. "
                 "Only after they say yes again, call place_order with this confirmation_id and user_reconfirmed=true.")
    else:
        instr = ("Show this preview to the user and wait for an explicit yes. "
                 "Then call place_order with this confirmation_id.")
    return PreviewOut(confirmation_id=conf.id, expires_at=conf.expires_at, cart=cart,
                      delivery_address=user.address or f"{user.city} (profile address)",
                      needs_reconfirmation=bool(reasons), reconfirm_reasons=reasons, instructions=instr)


def place(s: Session, user: User, confirmation_id: str, user_reconfirmed: bool = False) -> OrderOut:
    cid = (confirmation_id or "").strip()
    q = select(Confirmation).where(Confirmation.id == cid, Confirmation.user_id == user.id)
    if s.bind.dialect.name == "postgresql":
        q = q.with_for_update()  # two concurrent place_order calls can't both use one id
    conf = s.scalar(q)
    if not conf:  # unknown id, or someone else's id: same answer, so ids can't be probed
        raise ServiceError("invalid_confirmation", "No valid confirmation with that id. Call preview_order first.", 403)
    if conf.used_at:
        if conf.order_id:  # idempotent retry: return the order that was already placed
            out = _order_out(s, user, s.get(Order, conf.order_id))
            out.already_placed = True
            out.message = "This confirmation was already used; returning the existing order (no duplicate)."
            return out
        raise ServiceError("confirmation_used", "This confirmation id was already used.", 409)
    if _utc(conf.expires_at) < now():
        raise ServiceError("confirmation_expired",
                           "This confirmation id has expired. Call preview_order again and re-confirm with the user.", 403)
    items = cart_svc.validate_for_checkout(s, user)
    if cart_svc.cart_hash(items) != conf.cart_hash:
        raise ServiceError("cart_changed",
                           "The cart changed after the preview. Call preview_order again and re-confirm with the user.", 409)
    if conf.needs_reconfirm and not user_reconfirmed:
        raise ServiceError("reconfirmation_required",
                           "Not placed: " + "; ".join(conf.reconfirm_reasons) + ". Ask the user to confirm again; if "
                           "they say yes, call place_order again with user_reconfirmed=true.", 403)

    cart = cart_svc.view(s, user)
    r = items[0].dish.restaurant
    travel = restaurant_out(r, user).travel_minutes
    order = Order(user_id=user.id, restaurant_id=r.id, confirmation_id=conf.id, subtotal=cart.subtotal,
                  delivery_fee=cart.delivery_fee, taxes=cart.taxes, total=cart.total,
                  delivery_address=user.address or f"{user.city} (profile address)",
                  prep_minutes=max(i.dish.prep_minutes for i in items), travel_minutes=travel, placed_at=now())
    order.items = [OrderItem(dish_id=i.dish_id, name=i.dish.name, unit_price=i.dish.price, quantity=i.quantity)
                   for i in items]
    s.add(order)
    s.flush()
    conf.used_at, conf.order_id = now(), order.id
    cart_svc.clear(s, user)
    out = _order_out(s, user, order)
    out.message = "Order placed."
    return out


def _schedule(o: Order) -> list[tuple[str, float]]:
    """Minutes after placing when each status starts (before SIM_SPEED scaling)."""
    eta = o.prep_minutes + o.travel_minutes
    return [("PLACED", 0), ("ACCEPTED", 1), ("PREPARING", 2),
            ("OUT_FOR_DELIVERY", max(o.prep_minutes, 3)), ("DELIVERED", max(eta, 4))]


def status_of(o: Order, at: datetime | None = None) -> str:
    if o.cancelled_at:
        return "CANCELLED"
    elapsed = ((at or now()) - _utc(o.placed_at)).total_seconds() / 60 * SIM_SPEED
    current = "PLACED"
    for name, start in _schedule(o):
        if elapsed >= start:
            current = name
    return current


def _order_out(s: Session, user: User, o: Order) -> OrderOut:
    status = status_of(o)
    placed = _utc(o.placed_at)
    timeline = []
    for name, start in _schedule(o):
        at = placed + timedelta(minutes=start / SIM_SPEED)
        timeline.append({"status": name, "at": at.isoformat(), "done": STATUSES.index(name) <= STATUSES.index(status)
                         if status in STATUSES else at <= _utc(o.cancelled_at)})
    if o.cancelled_at:
        timeline.append({"status": "CANCELLED", "at": _utc(o.cancelled_at).isoformat(), "done": True})
    eta = o.prep_minutes + o.travel_minutes
    return OrderOut(order_id=o.id, status=status, restaurant_id=o.restaurant_id, restaurant_name=o.restaurant.name,
                    items=[CartLine(dish_id=i.dish_id, name=i.name, unit_price=i.unit_price, quantity=i.quantity,
                                    line_total=i.unit_price * i.quantity) for i in o.items],
                    total=o.total, delivery_address=o.delivery_address, placed_at=placed, eta_minutes=eta,
                    estimated_delivery_at=placed + timedelta(minutes=max(eta, 4) / SIM_SPEED), timeline=timeline)


def _get_order(s: Session, user: User, order_id: int | None) -> Order:
    q = select(Order).where(Order.user_id == user.id).options(selectinload(Order.items))
    o = s.scalar(q.where(Order.id == order_id)) if order_id else s.scalar(q.order_by(Order.id.desc()))
    if not o:  # other users' orders look exactly like missing ones (no IDOR)
        raise ServiceError("order_not_found", "No such order for this user." if order_id else "You have no orders yet.", 404)
    return o


def track(s: Session, user: User, order_id: int | None = None) -> OrderOut:
    return _order_out(s, user, _get_order(s, user, order_id))


def list_orders(s: Session, user: User, limit: int = 10) -> list[OrderOut]:
    rows = s.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.id.desc()).limit(limit)
                     .options(selectinload(Order.items)))
    return [_order_out(s, user, o) for o in rows]


def cancel(s: Session, user: User, order_id: int) -> CancelOut:
    o = _get_order(s, user, order_id)
    status = status_of(o)
    if status == "CANCELLED":
        return CancelOut(order_id=o.id, status=status, cancelled=True, message="Order was already cancelled.")
    if status not in CANCELLABLE:
        raise ServiceError("cannot_cancel", f"Order is {status}; it can only be cancelled before OUT_FOR_DELIVERY.", 409)
    o.cancelled_at = now()
    s.flush()
    return CancelOut(order_id=o.id, status="CANCELLED", cancelled=True, message="Order cancelled.")
