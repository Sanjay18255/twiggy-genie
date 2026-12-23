"""Passwords: bcrypt. Bearer tokens: random 32 bytes, stored only as a SHA-256 hash."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import TOKEN_DAYS
from app.models import ApiToken, User


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def check_password(pw: str, hashed: str | None) -> bool:
    return bool(hashed) and bcrypt.checkpw(pw.encode(), hashed.encode())


def _sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(s: Session, user: User, kind: str) -> str:
    token = "tw_" + secrets.token_urlsafe(32)
    s.add(ApiToken(user_id=user.id, token_hash=_sha256(token), kind=kind,
                   expires_at=datetime.now(timezone.utc) + timedelta(days=TOKEN_DAYS)))
    return token


def user_for_token(s: Session, token: str | None) -> User | None:
    if not token:
        return None
    row = s.scalar(select(ApiToken).where(ApiToken.token_hash == _sha256(token)))
    if not row:
        return None
    exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
    if exp < datetime.now(timezone.utc):
        return None
    return s.get(User, row.user_id)
