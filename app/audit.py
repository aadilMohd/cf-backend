import hashlib
import json
from dataclasses import dataclass
from datetime import timezone
from uuid import UUID

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.models.models import AuditAnchor, AuditLog

GENESIS_HASH = "0" * 64


def compute_hash(
    *, seq, business_id, actor_id, action, entity_type, entity_id,
    before_state, after_state, ip, device, created_at, prev_hash,
) -> str:
    payload = {
        "seq": seq,
        "business_id": str(business_id),
        "actor_id": str(actor_id) if actor_id else None,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "before_state": before_state,
        "after_state": after_state,
        "ip": ip,
        "device": device,
        "created_at": created_at.astimezone(timezone.utc).isoformat(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((prev_hash + canonical).encode()).hexdigest()


def entry_hash(entry: AuditLog) -> str:
    """Recomputes the hash of a stored entry from its own fields."""
    return compute_hash(
        seq=entry.seq, business_id=entry.business_id, actor_id=entry.actor_id,
        action=entry.action, entity_type=entry.entity_type, entity_id=entry.entity_id,
        before_state=entry.before_state, after_state=entry.after_state,
        ip=entry.ip, device=entry.device, created_at=entry.created_at,
        prev_hash=entry.prev_hash,
    )


def client_context(request: Request | None) -> tuple[str | None, str | None]:
    if request is None:
        return None, None
    ip = request.client.host if request.client else None
    device = (request.headers.get("user-agent") or "")[:200] or None
    return ip, device


def record(
    db: Session,
    *,
    business_id: UUID,
    actor_id: UUID | None,
    action: str,
    entity_type: str,
    entity_id=None,
    before: dict | None = None,
    after: dict | None = None,
    ip: str | None = None,
    device: str | None = None,
    request: Request | None = None,
) -> AuditLog:
    """Appends one entry to the business's chain, in the caller's transaction.
    The caller commits, so the entry lives or dies with the change it describes."""
    if request is not None and ip is None and device is None:
        ip, device = client_context(request)

    # One writer at a time per business: the lock is released at commit or rollback.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
               {"key": f"audit:{business_id}"})

    last = (
        db.query(AuditLog)
        .filter(AuditLog.business_id == business_id)
        .order_by(AuditLog.seq.desc())
        .first()
    )
    seq = last.seq + 1 if last else 1
    prev_hash = last.hash if last else GENESIS_HASH
    created_at = utcnow()
    before_state = jsonable_encoder(before) if before is not None else None
    after_state = jsonable_encoder(after) if after is not None else None
    entity = str(entity_id) if entity_id is not None else None

    entry = AuditLog(
        business_id=business_id, seq=seq, actor_id=actor_id, action=action,
        entity_type=entity_type, entity_id=entity,
        before_state=before_state, after_state=after_state,
        ip=ip, device=device, prev_hash=prev_hash, created_at=created_at,
        hash=compute_hash(
            seq=seq, business_id=business_id, actor_id=actor_id, action=action,
            entity_type=entity_type, entity_id=entity,
            before_state=before_state, after_state=after_state,
            ip=ip, device=device, created_at=created_at, prev_hash=prev_hash,
        ),
    )
    db.add(entry)
    db.flush()
    return entry


@dataclass
class ChainReport:
    ok: bool
    entries_checked: int
    head_seq: int | None
    head_hash: str | None
    problem: str | None = None      # sequence_gap, broken_link, hash_mismatch, anchor_mismatch, truncated
    broken_seq: int | None = None


def verify_chain(db: Session, business_id: UUID) -> ChainReport:
    """Walks the whole chain and reports the first problem. Loads all entries at once,
    which is fine for now; switch to paged reads when chains get large (S8.4)."""
    anchors = {
        a.head_seq: a.head_hash
        for a in db.query(AuditAnchor).filter(AuditAnchor.business_id == business_id)
    }
    entries = (
        db.query(AuditLog)
        .filter(AuditLog.business_id == business_id)
        .order_by(AuditLog.seq)
        .all()
    )

    prev_hash = GENESIS_HASH
    expected_seq = 1
    head_seq = None
    head_hash = None

    def broken(problem: str, seq: int) -> ChainReport:
        return ChainReport(False, expected_seq - 1, head_seq, head_hash, problem, seq)

    for entry in entries:
        if entry.seq != expected_seq:
            return broken("sequence_gap", expected_seq)
        if entry.prev_hash != prev_hash:
            return broken("broken_link", entry.seq)
        if entry_hash(entry) != entry.hash:
            return broken("hash_mismatch", entry.seq)
        if anchors.get(entry.seq, entry.hash) != entry.hash:
            return broken("anchor_mismatch", entry.seq)
        prev_hash = entry.hash
        head_seq = entry.seq
        head_hash = entry.hash
        expected_seq += 1

    if anchors and max(anchors) > (head_seq or 0):
        return broken("truncated", max(anchors))
    return ChainReport(True, expected_seq - 1, head_seq, head_hash)