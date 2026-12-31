from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.audit import audit
from app.schemas.business_schemas import BusinessCreate, BusinessOut, BusinessUpdate
from app.models.models import Business, BusinessMember, User
from app.core.permissions import require_permission
from app.core.security import get_current_user, get_db

router = APIRouter(prefix="/businesses", tags=["businesses"])

NON_NULLABLE = {"legal_name", "invoice_prefix", "default_terms_days"}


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
    request: Request,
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
        audit.record(
            db, business_id=business.id, actor_id=user.id, action="business.create",
            entity_type="business", entity_id=business.id,
            after={"legal_name": business.legal_name, "gstin": business.gstin},
            request=request,
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A business with this GSTIN already exists")
    db.refresh(business)
    return _out(business, "owner")


@router.get("/{business_id}", response_model=BusinessOut)
def get_business(
    business_id: UUID,
    member: BusinessMember = Depends(require_permission("business.view")),
    db: Session = Depends(get_db),
):
    return _out(db.get(Business, business_id), member.role)


@router.patch("/{business_id}", response_model=BusinessOut)
def update_business(
    business_id: UUID,
    payload: BusinessUpdate,
    request: Request,
    member: BusinessMember = Depends(require_permission("business.edit")),
    db: Session = Depends(get_db),
):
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

    before = {k: getattr(business, k) for k in data}
    for key, value in data.items():
        setattr(business, key, value)
    if business.gstin and business.pan and business.pan != business.gstin[2:12]:
        db.rollback()
        raise HTTPException(422, "PAN does not match GSTIN")

    audit.record(
        db, business_id=business_id, actor_id=member.user_id, action="business.update",
        entity_type="business", entity_id=business_id,
        before=before, after=data, request=request,
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "A business with this GSTIN already exists")
    db.refresh(business)
    return _out(business, member.role)