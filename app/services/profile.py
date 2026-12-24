"""Profile changes. An order must match what the user said yes to, so a change also cleans up what depended on the old profile."""
from sqlalchemy import delete
from sqlalchemy.orm import Session, selectinload

from app.models import CartItem, ChatState, Confirmation, User
from app.services.geo import address_point, normalise_city
from app.services.guardrails import dish_violations, normalise_allergens, normalise_diet

MATTERS = ("diet", "allergens", "city", "budget", "address", "lat", "lng")


def update(s: Session, u: User, *, diet=None, allergens=None, city=None, budget=None, address=None, name=None,
           lat=None, lng=None) -> list[str]:
    """Apply the given fields. Returns names of dishes taken out of the cart. Raises ValueError on a bad value."""
    before = {f: getattr(u, f) for f in MATTERS}
    if diet is not None:
        u.diet = normalise_diet(diet)
    if allergens is not None:
        u.allergens = normalise_allergens(allergens)
    if budget is not None:
        u.budget = budget
    if name is not None:
        u.name = name
    new_city = u.city if city is None else normalise_city(city)
    moved = new_city != u.city
    if address is not None or moved:
        address = (address or "").strip() or f"{new_city} city centre"
    if lat is not None or lng is not None or moved or (address is not None and address != u.address):
        u.lat, u.lng = address_point(city or u.city, lat, lng)  # an old map point doesn't belong to a new address
    u.city = new_city
    if address is not None:
        u.address = address
    if before == {f: getattr(u, f) for f in MATTERS}:
        return []

    # The preview the user saw may now have the wrong address, budget warning or dishes: they must see a new one.
    s.execute(delete(Confirmation).where(Confirmation.user_id == u.id, Confirmation.used_at.is_(None)))
    if st := s.get(ChatState, u.id):
        st.confirmation_id, st.reconfirm_reasons, st.yes_count = None, [], 0
    removed = []
    for i in s.query(CartItem).where(CartItem.user_id == u.id).options(selectinload(CartItem.dish)):
        if moved or dish_violations(u, i.dish):
            removed.append(i.dish.name)
            s.delete(i)
    s.flush()
    return removed
