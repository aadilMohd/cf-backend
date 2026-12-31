from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.services.audit import audit
from app.core.config import settings
from app.models.models import Business, BusinessInvite, BusinessMember, User
from app.services.notifications.notifications import send_sms
from app.core.permissions import PERMISSIONS, get_membership, require_permission
from app.core.security import get_current_user, get_db

router = APIRouter(tags=["members"])


class InviteMemberRequest(BaseModel):
    phone_number: str = Field(min_length=10, max_length=15)
    role: Literal["manager", "accountant", "staff"]


class ChangeRoleRequest(BaseModel):
    role: Literal["owner", "manager", "accountant", "staff"]


class MemberInviteOut(BaseModel):
    id: UUID
    business_id: UUID
    business_name: str | None = None
    phone_number: str
    role: str
    status: str
    expires_at: datetime


class MemberOut(BaseModel):
    user_id: UUID
    phone_number: str
    name: str | None = None
    role: str
    status: str


def _invite_out(invite: BusinessInvite, business_name: str | None) -> MemberInviteOut:
    return MemberInviteOut(
        id=invite.id, business_id=invite.business_id, business_name=business_name,
        phone_number=invite.phone_number, role=invite.role, status=invite.status,
        expires_at=invite.expires_at,
    )


def _active_owner_count(db: Session, business_id) -> int:
    return (
        db.query(BusinessMember)
        .filter(
            BusinessMember.business_id == business_id,
            BusinessMember.role == "owner",
            BusinessMember.status == "active",
        )
        .count()
    )


# ---------- Owner side ----------

@router.post("/businesses/{business_id}/members/invite",
             response_model=MemberInviteOut, status_code=201)
async def invite_member(
    business_id: UUID,
    payload: InviteMemberRequest,
    request: Request,
    _: BusinessMember = Depends(require_permission("members.manage")),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.phone_number == user.phone_number:
        raise HTTPException(400, "You cannot invite yourself")

    existing = db.query(User).filter(User.phone_number == payload.phone_number).first()
    if existing and get_membership(db, existing.id, business_id):
        raise HTTPException(409, "This person is already a member")

    expires = datetime.now(timezone.utc) + timedelta(days=settings.member_invite_ttl_days)
    invite = (
        db.query(BusinessInvite)
        .filter(
            BusinessInvite.business_id == business_id,
            BusinessInvite.phone_number == payload.phone_number,
            BusinessInvite.status == "pending",
        )
        .first()
    )
    if invite:  # re-inviting updates the pending invite instead of duplicating it
        invite.role = payload.role
        invite.expires_at = expires
        invite.invited_by = user.id
    else:
        invite = BusinessInvite(
            business_id=business_id, phone_number=payload.phone_number,
            role=payload.role, invited_by=user.id, expires_at=expires,
        )
        db.add(invite)
    db.flush()
    audit.record(
        db, business_id=business_id, actor_id=user.id, action="member.invite",
        entity_type="business_invite", entity_id=invite.id,
        after={"role": payload.role}, request=request,
    )
    db.commit()
    db.refresh(invite)

    business = db.get(Business, business_id)
    await send_sms(
        payload.phone_number,
        f"{user.name or 'Someone'} invited you to join {business.legal_name} on ChequeFlow. "
        f"Open the app to accept: chequeflow://join?invite_id={invite.id}",
    )
    return _invite_out(invite, business.legal_name)


@router.get("/businesses/{business_id}/member-invites", response_model=list[MemberInviteOut])
def list_pending_invites(
    business_id: UUID,
    _: BusinessMember = Depends(require_permission("members.manage")),
    db: Session = Depends(get_db),
):
    business = db.get(Business, business_id)
    rows = (
        db.query(BusinessInvite)
        .filter(BusinessInvite.business_id == business_id, BusinessInvite.status == "pending")
        .order_by(BusinessInvite.created_at.desc())
        .all()
    )
    return [_invite_out(r, business.legal_name) for r in rows]


@router.delete("/businesses/{business_id}/member-invites/{invite_id}")
def cancel_invite(
    business_id: UUID,
    invite_id: UUID,
    request: Request,
    member: BusinessMember = Depends(require_permission("members.manage")),
    db: Session = Depends(get_db),
):
    invite = db.get(BusinessInvite, invite_id)
    if not invite or invite.business_id != business_id or invite.status != "pending":
        raise HTTPException(404, "Invite not found")
    invite.status = "cancelled"
    invite.responded_at = datetime.now(timezone.utc)
    audit.record(
        db, business_id=business_id, actor_id=member.user_id, action="member.invite_cancel",
        entity_type="business_invite", entity_id=invite.id, request=request,
    )
    db.commit()
    return {"status": "ok"}


@router.get("/businesses/{business_id}/members", response_model=list[MemberOut])
def list_members(
    business_id: UUID,
    include_inactive: bool = False,
    _: BusinessMember = Depends(require_permission("members.view")),
    db: Session = Depends(get_db),
):
    query = (
        db.query(BusinessMember, User)
        .join(User, User.id == BusinessMember.user_id)
        .filter(BusinessMember.business_id == business_id)
    )
    if not include_inactive:
        query = query.filter(BusinessMember.status == "active")
    rows = query.order_by(BusinessMember.created_at.asc()).all()
    return [
        MemberOut(user_id=u.id, phone_number=u.phone_number, name=u.name,
                  role=m.role, status=m.status)
        for m, u in rows
    ]


@router.patch("/businesses/{business_id}/members/{user_id}", response_model=MemberOut)
def change_role(
    business_id: UUID,
    user_id: UUID,
    payload: ChangeRoleRequest,
    request: Request,
    admin: BusinessMember = Depends(require_permission("members.manage")),
    db: Session = Depends(get_db),
):
    target = get_membership(db, user_id, business_id)
    if not target:
        raise HTTPException(404, "Member not found")
    if target.role == "owner" and payload.role != "owner" and _active_owner_count(db, business_id) <= 1:
        raise HTTPException(409, "A business needs at least one owner")

    old_role = target.role
    target.role = payload.role
    audit.record(
        db, business_id=business_id, actor_id=admin.user_id, action="member.role_change",
        entity_type="user", entity_id=user_id,
        before={"role": old_role}, after={"role": payload.role}, request=request,
    )
    db.commit()
    person = db.get(User, user_id)
    return MemberOut(user_id=person.id, phone_number=person.phone_number, name=person.name,
                     role=target.role, status=target.status)


@router.delete("/businesses/{business_id}/members/{user_id}")
def remove_member(
    business_id: UUID,
    user_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    me = get_membership(db, user.id, business_id)
    if me is None:
        raise HTTPException(404, "Business not found")

    leaving = user_id == user.id
    if not leaving and me.role not in PERMISSIONS["members.manage"]:
        raise HTTPException(403, "You do not have permission to do this")

    target = me if leaving else get_membership(db, user_id, business_id)
    if not target:
        raise HTTPException(404, "Member not found")
    if target.role == "owner" and _active_owner_count(db, business_id) <= 1:
        raise HTTPException(409, "A business needs at least one owner")

    target.status = "deactivated"
    audit.record(
        db, business_id=business_id, actor_id=user.id,
        action="member.leave" if leaving else "member.remove",
        entity_type="user", entity_id=target.user_id,
        before={"status": "active"}, after={"status": "deactivated"}, request=request,
    )
    db.commit()
    return {"status": "ok"}


# ---------- Invitee side ----------

def _pending_invite_for(db: Session, invite_id: UUID, user: User) -> BusinessInvite:
    invite = db.get(BusinessInvite, invite_id)
    now = datetime.now(timezone.utc)
    if (
        not invite
        or invite.phone_number != user.phone_number
        or invite.status != "pending"
        or invite.expires_at < now
    ):
        raise HTTPException(404, "Invite not found or expired")
    return invite


@router.get("/member-invites/me", response_model=list[MemberInviteOut])
def my_invites(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    rows = (
        db.query(BusinessInvite, Business.legal_name)
        .join(Business, Business.id == BusinessInvite.business_id)
        .filter(
            BusinessInvite.phone_number == user.phone_number,
            BusinessInvite.status == "pending",
            BusinessInvite.expires_at > now,
        )
        .order_by(BusinessInvite.created_at.desc())
        .all()
    )
    return [_invite_out(invite, name) for invite, name in rows]


@router.post("/member-invites/{invite_id}/accept")
def accept_invite(
    invite_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invite = _pending_invite_for(db, invite_id, user)
    existing = (
        db.query(BusinessMember)
        .filter(BusinessMember.business_id == invite.business_id, BusinessMember.user_id == user.id)
        .first()
    )
    if existing:  # someone who was deactivated earlier is reactivated
        existing.role = invite.role
        existing.status = "active"
    else:
        db.add(BusinessMember(
            business_id=invite.business_id, user_id=user.id, role=invite.role,
            status="active", invited_by=invite.invited_by,
        ))
    invite.status = "accepted"
    invite.responded_at = datetime.now(timezone.utc)
    audit.record(
        db, business_id=invite.business_id, actor_id=user.id, action="member.join",
        entity_type="user", entity_id=user.id, after={"role": invite.role}, request=request,
    )
    db.commit()
    return {"status": "ok", "business_id": str(invite.business_id), "role": invite.role}


@router.post("/member-invites/{invite_id}/decline")
def decline_invite(
    invite_id: UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invite = _pending_invite_for(db, invite_id, user)
    invite.status = "declined"
    invite.responded_at = datetime.now(timezone.utc)
    audit.record(
        db, business_id=invite.business_id, actor_id=user.id, action="member.invite_decline",
        entity_type="business_invite", entity_id=invite.id, request=request,
    )
    db.commit()
    return {"status": "ok"}