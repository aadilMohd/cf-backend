from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import audit
from app.models.models import BusinessMember
from app.permissions import require_permission
from app.security import get_db

router = APIRouter(tags=["audit"])


class ChainReportOut(BaseModel):
    ok: bool
    entries_checked: int
    head_seq: int | None = None
    head_hash: str | None = None
    problem: str | None = None
    broken_seq: int | None = None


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