"""REST API: auth/profile (M1), the eval-token contract, and the Commerce API (M2) for the web app."""
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select

from app.db import session_scope
from app.models import User
from app.seed import TEST_PROFILES
from app.security import check_password, hash_password, issue_token, user_for_token
from app.services import cart as cart_svc
from app.services import catalog, orders, profile, suggest
from app.services.errors import ServiceError
from app.services.geo import address_point, normalise_city
from app.services.guardrails import normalise_allergens, normalise_diet

router = APIRouter(prefix="/api")


class ProfileIn(BaseModel):
    diet: str
    allergens: list[str] = []
    city: str
    budget: int = Field(500, ge=0, le=100000)
    address: str | None = Field(None, max_length=300)
    name: str | None = Field(None, max_length=100)
    lat: float | None = Field(None, ge=-90, le=90)    # exact address point; city centre if not given
    lng: float | None = Field(None, ge=-180, le=180)

    @field_validator("diet")
    @classmethod
    def _diet(cls, v): return normalise_diet(v)

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v): return normalise_allergens(v)

    @field_validator("city")
    @classmethod
    def _city(cls, v):
        c = normalise_city(v)
        if not c:
            raise ValueError("city must be one of Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune")
        return c


class SignupIn(ProfileIn):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)  # plain text: EmailStr rejects our own *.test logins
    password: str = Field(max_length=128)


def _profile(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "address": u.address, "city": u.city, "diet": u.diet,
            "allergens": u.allergens, "budget": u.budget, "lat": u.lat, "lng": u.lng,
            "shared_test_account": u.email in TEST_PROFILES}


def _new_user(p: ProfileIn, **extra) -> User:
    try:
        lat, lng = address_point(p.city, p.lat, p.lng)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return User(diet=p.diet, allergens=p.allergens, city=p.city, budget=p.budget, lat=lat, lng=lng,
                address=p.address or f"{p.city} city centre", name=p.name or "Twiggy user", **extra)


@router.post("/eval/token")
def eval_token(p: ProfileIn) -> dict:
    """Required contract: a FRESH user with this profile, and a bearer token for /mcp."""
    with session_scope() as s:
        u = _new_user(p, is_eval=True)
        s.add(u)
        s.flush()
        return {"token": issue_token(s, u, "eval")}


@router.post("/auth/signup")
def signup(body: SignupIn) -> dict:
    with session_scope() as s:
        if s.scalar(select(User).where(User.email == body.email.lower())):
            raise HTTPException(409, "Email already registered")
        u = _new_user(body, email=body.email.lower(), password_hash=hash_password(body.password))
        s.add(u)
        s.flush()
        return {"token": issue_token(s, u, "login"), "profile": _profile(u)}


@router.post("/auth/login")
def login(body: LoginIn) -> dict:
    with session_scope() as s:
        u = s.scalar(select(User).where(User.email == body.email.strip().lower()))
        if not u or not check_password(body.password, u.password_hash):
            raise HTTPException(401, "Wrong email or password")
        if u.email in TEST_PROFILES:  # shared logins: always start from the profile the README promises
            profile.update(s, u, **TEST_PROFILES[u.email])
        return {"token": issue_token(s, u, "login"), "profile": _profile(u)}


def _bearer(authorization: Annotated[str | None, Header()] = None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    return authorization[7:].strip()


def run(token: str, fn, *args, **kwargs):
    try:
        with session_scope() as s:
            u = user_for_token(s, token)
            if not u:
                raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
            return fn(s, u, *args, **kwargs)
    except ServiceError as e:
        raise HTTPException(e.status, {"code": e.code, "message": e.message}) from None


Token = Annotated[str, Depends(_bearer)]


@router.get("/me")
def me(token: Token) -> dict:
    return run(token, lambda s, u: _profile(u))


class ProfileUpdate(BaseModel):
    diet: str | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(None, ge=0, le=100000)
    address: str | None = Field(None, max_length=300)
    name: str | None = Field(None, max_length=100)
    city: str | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


@router.patch("/me")
def update_me(body: ProfileUpdate, token: Token) -> dict:
    """Change any profile fields. Voids an unconfirmed preview and removes cart dishes that no longer fit."""
    def _upd(s, u: User):
        try:
            removed = profile.update(s, u, **body.model_dump())
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        return {**_profile(u), "removed_from_cart": removed}
    return run(token, _upd)


@router.get("/restaurants")
def search(token: Token, query: str | None = None, cuisine: str | None = None, veg_only: bool = False,
           max_price: int | None = None, min_rating: float | None = None, max_eta_minutes: int | None = None,
           min_spice: int | None = None, max_spice: int | None = None, city: str | None = None,
           include_closed: bool = False, limit: int = 10):
    return run(token, catalog.search, query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
               min_rating=min_rating, max_eta_minutes=max_eta_minutes, min_spice=min_spice, max_spice=max_spice,
               city=city, include_closed=include_closed, limit=limit)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, token: Token, only_allowed: bool = False):
    return run(token, catalog.menu, restaurant_id, only_allowed=only_allowed)


@router.get("/suggestions")
def suggestions(token: Token) -> dict:
    return run(token, suggest.suggestions)


class AddIn(BaseModel):
    dish_id: str
    quantity: int = Field(1, ge=1, le=50)
    replace_cart: bool = False


@router.get("/cart")
def get_cart(token: Token):
    return run(token, cart_svc.view)


@router.post("/cart/items")
def add_item(body: AddIn, token: Token):
    return run(token, cart_svc.add, body.dish_id, body.quantity, body.replace_cart)


@router.put("/cart/items/{dish_id}")
def set_item(dish_id: str, quantity: int, token: Token):
    return run(token, cart_svc.set_quantity, dish_id, quantity)


@router.delete("/cart")
def clear(token: Token):
    return run(token, cart_svc.clear)


class PlaceIn(BaseModel):
    confirmation_id: str
    user_reconfirmed: bool = False


@router.post("/orders/preview")
def preview(token: Token):
    return run(token, orders.preview)


@router.post("/orders")
def place(body: PlaceIn, token: Token):
    return run(token, orders.place, body.confirmation_id, body.user_reconfirmed)


@router.get("/orders")
def list_orders(token: Token):
    return run(token, orders.list_orders)


@router.get("/orders/{order_id}")
def track(order_id: int, token: Token):
    return run(token, orders.track, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel(order_id: int, token: Token):
    return run(token, orders.cancel, order_id)
