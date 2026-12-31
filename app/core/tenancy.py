from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.models.models import Business, BusinessMember, User
from app.core.permissions import PERMISSIONS
from app.core.security import get_current_user, get_db


@dataclass
class ActiveBusiness:
    business_id: UUID
    role: str
    user: User


def get_active_business(
    x_business_id: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ActiveBusiness:
    memberships = (
        db.query(BusinessMember)
        .filter(BusinessMember.user_id == user.id, BusinessMember.status == "active")
        .all()
    )
    if x_business_id is None:
        if not memberships:
            raise HTTPException(403, "No active business")
        if len(memberships) > 1:
            raise HTTPException(400, "X-Business-Id header required")
        member = memberships[0]
    else:
        try:
            wanted = UUID(x_business_id)
        except ValueError:
            raise HTTPException(404, "Business not found")
        member = next((m for m in memberships if m.business_id == wanted), None)
        if member is None:
            raise HTTPException(404, "Business not found")
    return ActiveBusiness(business_id=member.business_id, role=member.role, user=user)


def require_active_permission(permission: str):
    allowed = PERMISSIONS[permission]

    def dependency(active: ActiveBusiness = Depends(get_active_business)) -> ActiveBusiness:
        if active.role not in allowed:
            raise HTTPException(403, "You do not have permission to do this")
        return active

    return dependency


def first_business_id(db: Session, user_id) -> UUID | None:
    row = (
        db.query(BusinessMember.business_id)
        .join(Business, Business.id == BusinessMember.business_id)
        .filter(BusinessMember.user_id == user_id, BusinessMember.status == "active")
        .order_by(Business.created_at.asc())
        .first()
    )
    return row[0] if row else None