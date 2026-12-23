"""Search and menus (M2). All results are computed for one user: ETA from their address, safety from their profile."""
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import ENFORCE_OPEN_HOURS
from app.models import Dish, Restaurant, User
from app.schemas import DishOut, MenuOut, RestaurantOut, SearchOut, SearchResult
from app.services.errors import ServiceError
from app.services.geo import haversine_km, normalise_city, travel_minutes
from app.services.guardrails import clean_untrusted_text, dish_violations

IST = ZoneInfo("Asia/Kolkata")


def within_open_hours(open_hours: str, now: datetime | None = None) -> bool:
    """'10:00-23:00' or overnight '18:00-02:00', in IST."""
    now = (now or datetime.now(IST)).astimezone(IST)
    start, end = open_hours.split("-")
    s = int(start[:2]) * 60 + int(start[3:])
    e = int(end[:2]) * 60 + int(end[3:])
    m = now.hour * 60 + now.minute
    return s <= m < e if s < e else (m >= s or m < e)


def is_open_now(r: Restaurant) -> bool:
    """The dataset's is_open flag is the rule. Opening hours are enforced too only if ENFORCE_OPEN_HOURS=true."""
    if not r.is_open:
        return False
    return within_open_hours(r.open_hours) if ENFORCE_OPEN_HOURS else True


def restaurant_out(r: Restaurant, user: User) -> RestaurantOut:
    km = haversine_km(user.lat, user.lng, r.lat, r.lng)
    desc, flagged = clean_untrusted_text(r.description)
    return RestaurantOut(
        id=r.id, name=r.name, city=r.city, cuisine=r.cuisine, rating=r.rating, is_open=is_open_now(r),
        open_hours=r.open_hours, price_band=r.price_band, distance_km=round(km, 1),
        travel_minutes=travel_minutes(km), description=desc, description_flagged=flagged)


def dish_out(d: Dish, user: User, travel: int) -> DishOut:
    reasons = dish_violations(user, d)
    return DishOut(
        id=d.id, name=d.name, veg_type=d.veg_type, jain_friendly=d.jain_friendly, spice_level=d.spice_level,
        allergens=list(d.allergens or []), price=d.price, prep_minutes=d.prep_minutes, rating=d.rating,
        eta_minutes=d.prep_minutes + travel, allowed_for_you=not reasons, blocked_reasons=reasons)


def get_restaurant(s: Session, restaurant_id: str) -> Restaurant:
    r = s.get(Restaurant, (restaurant_id or "").strip().upper())
    if not r:
        raise ServiceError("restaurant_not_found", f"No restaurant with id {restaurant_id!r}", 404)
    return r


def search(s: Session, user: User, *, query: str | None = None, cuisine: str | None = None,
           city: str | None = None, veg_only: bool = False, max_price: int | None = None,
           min_rating: float | None = None, max_eta_minutes: int | None = None, min_spice: int | None = None,
           max_spice: int | None = None, include_closed: bool = False, limit: int = 10) -> SearchOut:
    city_name = normalise_city(city) if city else user.city
    if not city_name:
        raise ServiceError("bad_city", f"Unknown city {city!r}")
    rs = s.scalars(select(Restaurant).where(Restaurant.city == city_name)
                   .options(selectinload(Restaurant.dishes))).all()
    q = (query or "").strip().lower()
    results = []
    for r in rs:
        if cuisine and cuisine.strip().lower() not in r.cuisine.lower():
            continue
        if min_rating is not None and r.rating < min_rating:
            continue
        open_now = is_open_now(r)
        if not open_now and not include_closed:
            continue
        ro = restaurant_out(r, user)
        name_hit = bool(q) and (q in r.name.lower() or q in r.cuisine.lower())
        dishes = []
        for d in r.dishes:
            if dish_violations(user, d):          # only dishes this user can actually order
                continue
            if veg_only and d.veg_type != "veg":
                continue
            if max_price is not None and d.price > max_price:
                continue
            if min_spice is not None and d.spice_level < min_spice:
                continue
            if max_spice is not None and d.spice_level > max_spice:
                continue
            if max_eta_minutes is not None and d.prep_minutes + ro.travel_minutes > max_eta_minutes:
                continue
            if q and not name_hit and not _matches(q, d.name):
                continue
            dishes.append(dish_out(d, user, ro.travel_minutes))
        if not dishes:
            continue
        dishes.sort(key=lambda x: (-x.rating, x.price))
        results.append(SearchResult(**ro.model_dump(), min_eta_minutes=min(x.eta_minutes for x in dishes),
                                    matching_dishes=dishes[:5]))
    results.sort(key=lambda x: (-x.rating, x.min_eta_minutes or 999))
    filters = {k: v for k, v in dict(query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
                                       min_rating=min_rating, max_eta_minutes=max_eta_minutes, min_spice=min_spice,
                                       max_spice=max_spice, include_closed=include_closed).items() if v not in (None, False, "")}
    filters["your_diet"] = user.diet
    filters["your_allergens"] = list(user.allergens or [])
    return SearchOut(city=city_name, filters=filters, results=results[:max(1, min(limit, 30))])


def _matches(q: str, name: str) -> bool:
    name = name.lower()
    words = [w for w in q.replace(",", " ").split() if len(w) > 2]
    return q in name or (bool(words) and all(w.rstrip("s") in name for w in words))


def menu(s: Session, user: User, restaurant_id: str, *, only_allowed: bool = False,
         max_price: int | None = None, veg_only: bool = False) -> MenuOut:
    r = get_restaurant(s, restaurant_id)
    ro = restaurant_out(r, user)
    dishes = [dish_out(d, user, ro.travel_minutes) for d in r.dishes]
    if only_allowed:
        dishes = [d for d in dishes if d.allowed_for_you]
    if veg_only:
        dishes = [d for d in dishes if d.veg_type == "veg"]
    if max_price is not None:
        dishes = [d for d in dishes if d.price <= max_price]
    return MenuOut(restaurant=ro, dishes=dishes)
