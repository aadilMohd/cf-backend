import json
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.audit import audit
from app.core.config import settings
from app.core.clock import utcnow
from app.core.database import SessionLocal
from app.models.models import AuditAnchor, AuditLog

logger = logging.getLogger(__name__)


def anchor_business(db: Session, business_id: UUID) -> AuditAnchor | None:
    """Records the chain's current head. Returns None if there is nothing new to anchor,
    or if the chain does not verify."""
    head = (
        db.query(AuditLog)
        .filter(AuditLog.business_id == business_id)
        .order_by(AuditLog.seq.desc())
        .first()
    )
    if head is None:
        return None

    last = (
        db.query(AuditAnchor)
        .filter(AuditAnchor.business_id == business_id)
        .order_by(AuditAnchor.head_seq.desc())
        .first()
    )
    if last and last.head_seq == head.seq:
        return None

    report = audit.verify_chain(db, business_id)
    if not report.ok:
        logger.error("Audit chain for %s is broken (%s at seq %s); not anchoring",
                     business_id, report.problem, report.broken_seq)
        return None

    anchor = AuditAnchor(
        business_id=business_id, head_seq=head.seq, head_hash=head.hash, anchored_at=utcnow(),
    )
    db.add(anchor)
    db.flush()
    return anchor


def anchor_all(db: Session) -> list[AuditAnchor]:
    business_ids = [row[0] for row in db.query(AuditLog.business_id).distinct().all()]
    anchors = []
    for business_id in business_ids:
        anchor = anchor_business(db, business_id)
        if anchor:
            anchors.append(anchor)
    return anchors


def write_anchor_file(anchors: list[AuditAnchor], directory) -> Path:
    """Appends one JSON line per anchor to a dated file. Ship this file to storage that
    the application and database cannot modify (S3 object lock or similar, story O3)."""
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"anchors-{utcnow().date().isoformat()}.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        for a in anchors:
            handle.write(json.dumps({
                "business_id": str(a.business_id),
                "head_seq": a.head_seq,
                "head_hash": a.head_hash,
                "anchored_at": a.anchored_at.isoformat(),
            }) + "\n")
    return path


def run_anchor_job() -> None:
    db = SessionLocal()
    try:
        anchors = anchor_all(db)
        db.commit()
        if anchors:
            write_anchor_file(anchors, settings.audit_anchor_dir)
        logger.info("Anchored %d audit chains", len(anchors))
    except Exception:
        db.rollback()
        logger.exception("Audit anchor job failed")
    finally:
        db.close()


if __name__ == "__main__":
    run_anchor_job()