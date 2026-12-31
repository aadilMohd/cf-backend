from uuid import UUID

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from app.models.models import BusinessMember, User
from app.core.security import get_current_user, get_db

ROLES = ("owner", "manager", "accountant", "staff")

# One table for every protected action. Later epics add rows here.
PERMISSIONS: dict[str, set[str]] = {
    "business.view": set(ROLES),
    "business.edit": {"owner"},
    "members.view": {"owner", "manager"},
    "members.manage": {"owner"},
    "audit.view": {"owner", "manager", "accountant"},
    "cheque.view": set(ROLES),
    "cheque.create": {"owner", "manager", "accountant"},
    "cheque.sign": {"owner"},
    "cheque.cancel": {"owner", "manager"},
    "cheque.encash": {"owner", "manager", "accountant"},
}


def get_membership(db: Session, user_id, business_id) -> BusinessMember | None:
    return (
        db.query(BusinessMember)
        .filter(
            BusinessMember.business_id == business_id,
            BusinessMember.user_id == user_id,
            BusinessMember.status == "active",
        )
        .first()
    )


def require_permission(permission: str):
    allowed = PERMISSIONS[permission]  # a typo here fails at startup, not at runtime

    def dependency(
        business_id: UUID,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> BusinessMember:
        member = get_membership(db, user.id, business_id)
        if member is None:
            raise HTTPException(404, "Business not found")  # not a member: don't reveal it exists
        if member.role not in allowed:
            raise HTTPException(403, "You do not have permission to do this")
        return member

    return dependency