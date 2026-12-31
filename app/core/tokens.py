import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import jwt

from app.core.config import settings
from app.models.models import UserSession


def hash_refresh(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_access_token(user_id, session_id) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "typ": "access",
        "sub": str(user_id),
        "sid": str(session_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def create_reauth_token(user_id, session_id) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "typ": "reauth",
        "sub": str(user_id),
        "sid": str(session_id),
        "iat": now,
        "exp": now + timedelta(seconds=settings.reauth_ttl_seconds),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm="HS256")


def start_session(db, user, device_name=None):
    now = datetime.now(timezone.utc)
    refresh = secrets.token_urlsafe(48)
    session = UserSession(
        user_id=user.id,
        refresh_hash=hash_refresh(refresh),
        device_name=device_name,
        last_seen_at=now,
        expires_at=now + timedelta(days=settings.refresh_token_days),
    )
    db.add(session)
    db.flush()  # assigns session.id
    return session, refresh


def token_response(user, session, refresh) -> dict:
    return {
        "access_token": create_access_token(user.id, session.id),
        "refresh_token": refresh,
        "token_type": "bearer",
        "expires_in": settings.access_token_minutes * 60,
        "user_id": str(user.id),
    }