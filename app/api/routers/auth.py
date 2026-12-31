import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.services.business.business_service import create_personal_business
from app.core.config import settings
from app.models.models import OtpCode, User, UserSession
from app.core.security import get_current_session, get_current_user, get_db
from app.services.cheques.state_transition import resolve_pending_cheques_for_user
from app.core.tokens import create_reauth_token, hash_refresh, start_session, token_response
from app.core.ratelimit import rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])


def _hash_code(session_token: str, code: str) -> str:
    msg = f"{session_token}:{code}".encode()
    return hmac.new(settings.jwt_secret.encode(), msg, hashlib.sha256).hexdigest()


def _new_code() -> str:
    if settings.environment in ("dev", "test"):
        return "123456"  # fixed code only outside production
    return f"{secrets.randbelow(10**6):06d}"


def _consume_otp(db: Session, session_token: str, code: str) -> OtpCode:
    now = datetime.now(timezone.utc)
    otp = db.query(OtpCode).filter(OtpCode.session_token == session_token).first()
    if not otp or otp.consumed_at or otp.expires_at < now:
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    if otp.attempts >= settings.otp_max_attempts:
        raise HTTPException(status_code=429, detail="Too many attempts. Request a new code.")
    if not hmac.compare_digest(otp.code_hash, _hash_code(otp.session_token, code)):
        otp.attempts += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    otp.consumed_at = now
    db.commit()
    return otp


class OTPRequest(BaseModel):
    phone_number: str


@router.post("/otp/request",dependencies=[Depends(rate_limit("otp_request", 10, 60))])
def request_otp(payload: OTPRequest, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)

    recent = (
        db.query(OtpCode)
        .filter(
            OtpCode.phone_number == payload.phone_number,
            OtpCode.created_at > now - timedelta(seconds=settings.otp_resend_cooldown_seconds),
        )
        .first()
    )
    if recent:
        raise HTTPException(429, "Please wait before requesting another code")

    session_token = str(uuid.uuid4())
    code = _new_code()
    db.add(OtpCode(
        session_token=session_token,
        phone_number=payload.phone_number,
        code_hash=_hash_code(session_token, code),
        expires_at=now + timedelta(seconds=settings.otp_ttl_seconds),
        created_at=now,
    ))
    db.commit()

    # TODO: send `code` through the SMS provider (MSG91) when settings.use_real_otp is on
    return {"session_token": session_token}


class OTPVerify(BaseModel):
    session_token: str
    code: str
    device_name: str | None = None


@router.post("/otp/verify", dependencies=[Depends(rate_limit("otp_verify", 20, 60))])
def verify_otp(payload: OTPVerify, db: Session = Depends(get_db)):
    otp = _consume_otp(db, payload.session_token, payload.code)

    user = db.query(User).filter(User.phone_number == otp.phone_number).first()
    is_new_user = user is None

    if is_new_user:
        user = User(phone_number=otp.phone_number)
        db.add(user)
        db.commit()
        db.refresh(user)
        business = create_personal_business(db, user)
        resolve_pending_cheques_for_user(db, user, business)
        db.commit()

    session, refresh = start_session(db, user, payload.device_name)
    db.commit()
    return {**token_response(user, session, refresh), "is_new_user": is_new_user}


class RefreshRequest(BaseModel):
    refresh_token: str


@router.post("/refresh", dependencies=[Depends(rate_limit("refresh", 30, 60))])
def refresh_tokens(payload: RefreshRequest, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    h = hash_refresh(payload.refresh_token)

    session = db.query(UserSession).filter(UserSession.refresh_hash == h).first()
    if not session:
        # An old token being replayed means it was copied: kill that session.
        reused = db.query(UserSession).filter(UserSession.previous_refresh_hash == h).first()
        if reused and not reused.revoked_at:
            reused.revoked_at = now
            db.commit()
        raise HTTPException(401, "Invalid refresh token")
    if session.revoked_at or session.expires_at < now:
        raise HTTPException(401, "Session expired")

    user = db.get(User, session.user_id)
    new_refresh = secrets.token_urlsafe(48)
    session.previous_refresh_hash = session.refresh_hash
    session.refresh_hash = hash_refresh(new_refresh)
    session.last_seen_at = now
    db.commit()
    return token_response(user, session, new_refresh)


@router.post("/logout")
def logout(
    session: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
):
    session.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return {"status": "ok"}


@router.post("/logout-all")
def logout_all(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    (
        db.query(UserSession)
        .filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .update({UserSession.revoked_at: now})
    )
    db.commit()
    return {"status": "ok"}


class SessionOut(BaseModel):
    id: UUID
    device_name: str | None = None
    created_at: datetime | None = None
    last_seen_at: datetime | None = None
    current: bool


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(
    user: User = Depends(get_current_user),
    current: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    rows = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
        .order_by(UserSession.created_at.desc())
        .all()
    )
    return [
        SessionOut(
            id=row.id,
            device_name=row.device_name,
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
            current=(row.id == current.id),
        )
        for row in rows
    ]


@router.delete("/sessions/{session_id}")
def revoke_session(
    session_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = (
        db.query(UserSession)
        .filter(UserSession.id == session_id, UserSession.user_id == user.id)
        .first()
    )
    if not row:
        raise HTTPException(404, "Session not found")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return {"status": "ok"}


class ReauthRequest(BaseModel):
    session_token: str
    code: str


@router.post("/reauth")
def reauth(
    payload: ReauthRequest,
    user: User = Depends(get_current_user),
    session: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
):
    otp = _consume_otp(db, payload.session_token, payload.code)
    if otp.phone_number != user.phone_number:
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    return {
        "reauth_token": create_reauth_token(user.id, session.id),
        "expires_in": settings.reauth_ttl_seconds,
    }