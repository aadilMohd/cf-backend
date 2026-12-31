from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.models import User, UserSession

bearer_scheme = HTTPBearer()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_session(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> UserSession:
    try:
        payload = jwt.decode(credentials.credentials, settings.jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid Token")

    if payload.get("typ") != "access":
        raise HTTPException(status_code=401, detail="Invalid Token")

    try:
        session_id = UUID(str(payload.get("sid", "")))
    except ValueError:
        raise HTTPException(status_code=401, detail="Session required, please log in again")

    now = datetime.now(timezone.utc)
    session = db.get(UserSession, session_id)
    if (
        session is None
        or session.revoked_at is not None
        or session.expires_at < now
        or str(session.user_id) != payload.get("sub")
    ):
        raise HTTPException(status_code=401, detail="Session expired or revoked")

    # touch last_seen at most every 5 minutes to avoid a write on every request
    if session.last_seen_at is None or now - session.last_seen_at > timedelta(minutes=5):
        session.last_seen_at = now
        db.commit()
    return session


def get_current_user(
    session: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> User:
    user = db.get(User, session.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="User not found")
    return user


def require_recent_auth(
    x_reauth_token: str | None = Header(default=None),
    session: UserSession = Depends(get_current_session),
) -> None:
    """Demands a fresh OTP confirmation (X-Reauth-Token) for sensitive actions."""
    if not settings.step_up_required:
        return
    if not x_reauth_token:
        raise HTTPException(status_code=403, detail="reauth_required")
    try:
        payload = jwt.decode(x_reauth_token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.InvalidTokenError:  # includes expired
        raise HTTPException(status_code=403, detail="reauth_required")
    if (
        payload.get("typ") != "reauth"
        or payload.get("sid") != str(session.id)
        or payload.get("sub") != str(session.user_id)
    ):
        raise HTTPException(status_code=403, detail="reauth_required")