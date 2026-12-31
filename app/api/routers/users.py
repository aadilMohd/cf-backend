from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.models.models import User
from app.schemas.schemas import UserSearchResult
from app.core.security import get_current_user, get_db


class PublicKeyUpload(BaseModel):
    public_key_pem: str


class FcmTokenUpdate(BaseModel):
    fcm_token: str


router = APIRouter(prefix="/users", tags=["users"])


@router.get("/search", response_model=UserSearchResult)
def search_user(
    phone: str = Query(..., min_length=10, max_length=15),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user = db.query(User).filter(User.phone_number == phone).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No user found with that number",
        )
    return user


@router.put("/me/public-key")
def upload_public_key(
    payload: PublicKeyUpload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        key = serialization.load_pem_public_key(payload.public_key_pem.encode())
    except ValueError:
        raise HTTPException(400, "Invalid PEM public key")
    if not isinstance(key, Ed25519PublicKey):
        raise HTTPException(400, "Ed25519 public key required")

    current_user.public_key = payload.public_key_pem
    db.commit()
    return {"status": "ok"}


@router.put("/me/fcm-token")
def update_fcm_token(
    payload: FcmTokenUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user.fcm_token = payload.fcm_token
    db.commit()
    return {"status": "ok"}