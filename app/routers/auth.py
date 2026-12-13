import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.models.models import OtpCode, User
from app.security import get_db
from app.state_transition import resolve_pending_cheques_for_user

router = APIRouter(prefix="/auth", tags=["auth"])


def _hash_code(session_token: str, code: str) -> str:
    msg = f"{session_token}:{code}".encode()
    return hmac.new(settings.jwt_secret.encode(), msg, hashlib.sha256).hexdigest()


def _new_code() -> str:
    if settings.environment in ("dev", "test"):
        return "123456"  # fixed code only outside production
    return f"{secrets.randbelow(10**6):06d}"


class OTPRequest(BaseModel):
    phone_number: str


@router.post("/otp/request")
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


@router.post("/otp/verify")
def verify_otp(payload: OTPVerify, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)

    otp = db.query(OtpCode).filter(OtpCode.session_token == payload.session_token).first()
    if not otp or otp.consumed_at or otp.expires_at < now:
        raise HTTPException(status_code=400, detail="Invalid or expired code")
    if otp.attempts >= settings.otp_max_attempts:
        raise HTTPException(status_code=429, detail="Too many attempts. Request a new code.")

    if not hmac.compare_digest(otp.code_hash, _hash_code(otp.session_token, payload.code)):
        otp.attempts += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid or expired code")

    otp.consumed_at = now
    db.commit()

    user = db.query(User).filter(User.phone_number == otp.phone_number).first()
    is_new_user = user is None

    if is_new_user:
        user = User(phone_number=otp.phone_number)
        db.add(user)
        db.commit()
        db.refresh(user)
        resolve_pending_cheques_for_user(db, user)
        db.commit()

    token = jwt.encode(
        {"sub": str(user.id), "exp": datetime.now(timezone.utc) + timedelta(days=30)},
        settings.jwt_secret,
        algorithm="HS256",
    )
    return {"access_token": token, "user_id": str(user.id), "is_new_user": is_new_user}