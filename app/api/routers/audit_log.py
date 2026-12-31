from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.services.audit import audit
from app.models.models import AuditLog, BusinessMember, User
from app.core.permissions import require_permission
from app.core.security import get_db

router = APIRouter(tags=["audit"])


class ChainReportOut(BaseModel):
    ok: bool
    entries_checked: int
    head_seq: int | None = None
    head_hash: str | None = None
    problem: str | None = None
    broken_seq: int | None = None


class AuditEntryOut(BaseModel):
    seq: int
    created_at: datetime
    actor_id: UUID | None = None
    actor_name: str | None = None
    action: str
    entity_type: str
    entity_id: str | None = None
    before_state: Any | None = None
    after_state: Any | None = None
    ip: str | None = None
    device: str | None = None
    hash: str


class AuditPage(BaseModel):
    items: list[AuditEntryOut]
    next_before_seq: int | None = None


@router.get("/businesses/{business_id}/audit/verify", response_model=ChainReportOut)
def verify_audit_chain(
    business_id: UUID,
    _: BusinessMember = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    report = audit.verify_chain(db, business_id)
    return ChainReportOut(
        ok=report.ok, entries_checked=report.entries_checked,
        head_seq=report.head_seq, head_hash=report.head_hash,
        problem=report.problem, broken_seq=report.broken_seq,
    )


@router.get("/businesses/{business_id}/audit", response_model=AuditPage)
def list_audit(
    business_id: UUID,
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = Query(None, description="Exact action, or a prefix ending in a dot such as 'cheque.'"),
    actor_id: UUID | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    before_seq: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=200),
    member: BusinessMember = Depends(require_permission("audit.view")),
    db: Session = Depends(get_db),
):
    query = (
        db.query(AuditLog, User.name)
        .outerjoin(User, User.id == AuditLog.actor_id)
        .filter(AuditLog.business_id == business_id)
    )
    if entity_type:
        query = query.filter(AuditLog.entity_type == entity_type)
    if entity_id:
        query = query.filter(AuditLog.entity_id == entity_id)
    if action:
        if action.endswith("."):
            query = query.filter(AuditLog.action.startswith(action, autoescape=True))
        else:
            query = query.filter(AuditLog.action == action)
    if actor_id:
        query = query.filter(AuditLog.actor_id == actor_id)
    if since:
        query = query.filter(AuditLog.created_at >= since)
    if until:
        query = query.filter(AuditLog.created_at <= until)
    if before_seq:
        query = query.filter(AuditLog.seq < before_seq)

    rows = query.order_by(AuditLog.seq.desc()).limit(limit + 1).all()
    has_more = len(rows) > limit
    rows = rows[:limit]

    show_network_details = member.role == "owner"
    items = [
        AuditEntryOut(
            seq=entry.seq,
            created_at=entry.created_at,
            actor_id=entry.actor_id,
            actor_name=actor_name,
            action=entry.action,
            entity_type=entry.entity_type,
            entity_id=entry.entity_id,
            before_state=entry.before_state,
            after_state=entry.after_state,
            ip=entry.ip if show_network_details else None,
            device=entry.device if show_network_details else None,
            hash=entry.hash,
        )
        for entry, actor_name in rows
    ]
    return AuditPage(items=items, next_before_seq=rows[-1][0].seq if has_more else None)