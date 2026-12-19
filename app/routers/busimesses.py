from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.business_schemas import BusinessCreate, BusinessOut, BusinessUpdate
from app.models.models import Business, BusinessMember, User
from app.security import get_current_user, get_db

router = APIRouter(prefix="/businesses", tags=["businesses"])

NON_NULLABLE = {"legal_name", "invoice_prefix", "default_terms_days"}


def _member(db: Session, user_id, business_id) -> BusinessMember | None:
    return (
        db.query(BusinessMember)
        .filter(
            BusinessMember.business_id == business_id,
            BusinessMember.user_id == user_id,
            BusinessMember.status == "active",
        )
        .first()
    )


def _out(business: Business, role: str) -> BusinessOut:
    out = BusinessOut.model_validate(business)
    out.role = role
    return out


@router.get("/me", response_model=list[BusinessOut])
def my_businesses(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Business, BusinessMember.role)
        .join(BusinessMember, BusinessMember.business_id == Business.id)
        .filter(BusinessMember.user_id == user.id, BusinessMember.status == "active")
        .order_by(Business.created_at.asc())
        .all()
    )
    return [_out(business, role) for business, role in rows]


@router.post("", response_model=BusinessOut, status_code=201)
def create_business(
    payload: BusinessCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data = payload.model_dump()
    if data["gstin"] and not data["pan"]:
        data["pan"] = data["gstin"][2:12]
    if data["gstin"] and db.query(Business).filter(Business.gstin == data["gstin"]).first():
        raise HTTPException(409, "A business with this GSTIN already exists")

    business = Business(**data)
    db.add(business)
    try:
        db.flush()
        db.add(BusinessMember(business_id=business.id, user_id=user.id, role="owner"))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A business with this GSTIN already exists")
    db.refresh(business)
    return _out(business, "owner")


@router.get("/{business_id}", response_model=BusinessOut)
def get_business(
    business_id: UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    member = _member(db, user.id, business_id)
    if not member:
        raise HTTPException(404, "Business not found")
    return _out(db.get(Business, business_id), member.role)


@router.patch("/{business_id}", response_model=BusinessOut)
def update_business(
    business_id: UUID,
    payload: BusinessUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    member = _member(db, user.id, business_id)
    if not member:
        raise HTTPException(404, "Business not found")
    if member.role != "owner":
        raise HTTPException(403, "Only the owner can edit the business")

    business = db.get(Business, business_id)
    data = {
        k: v for k, v in payload.model_dump(exclude_unset=True).items()
        if not (v is None and k in NON_NULLABLE)
    }
    if data.get("gstin"):
        clash = db.query(Business).filter(
            Business.gstin == data["gstin"], Business.id != business.id
        ).first()
        if clash:
            raise HTTPException(409, "A business with this GSTIN already exists")
        data.setdefault("pan", data["gstin"][2:12])

    for key, value in data.items():
        setattr(business, key, value)
    if business.gstin and business.pan and business.pan != business.gstin[2:12]:
        db.rollback()
        raise HTTPException(422, "PAN does not match GSTIN")

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A business with this GSTIN already exists")
    db.refresh(business)
    return _out(business, member.role)