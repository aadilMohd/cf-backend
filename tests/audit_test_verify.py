import json
from uuid import UUID

from sqlalchemy import text

from conftest import auth_header, business_id, client, join_business, random_phone, register_user
from test_audit import _add
from app.services.audit import audit
from app.services.audit import audit_anchor
from app.models.models import AuditAnchor


def _chain(db, user, n=3):
    bid = business_id(user)
    rows = [_add(db, bid, user, i) for i in range(1, n + 1)]
    db.commit()
    return bid, rows


def _allow_tampering(db):
    db.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_no_change"))


def test_intact_chain_verifies(drawer, db_session):
    bid, rows = _chain(db_session, drawer)
    last_seq, last_hash = rows[-1].seq, rows[-1].hash
    report = audit.verify_chain(db_session, UUID(bid))
    assert report.ok
    assert report.entries_checked == last_seq
    assert report.head_hash == last_hash


def test_edited_entry_is_detected(drawer, db_session):
    bid, rows = _chain(db_session, drawer)
    seq = rows[1].seq
    _allow_tampering(db_session)
    db_session.execute(
        text("UPDATE audit_logs SET after_state = CAST(:v AS jsonb) "
             "WHERE business_id = :b AND entity_id = '2'"),
        {"v": '{"n": 999}', "b": bid},
    )
    db_session.expire_all()

    report = audit.verify_chain(db_session, UUID(bid))
    assert not report.ok
    assert report.problem == "hash_mismatch"
    assert report.broken_seq == seq


def test_deleted_entry_is_detected(drawer, db_session):
    bid, rows = _chain(db_session, drawer)
    seq = rows[1].seq
    _allow_tampering(db_session)
    db_session.execute(text("DELETE FROM audit_logs WHERE business_id = :b AND entity_id = '2'"),
                       {"b": bid})
    db_session.expire_all()

    report = audit.verify_chain(db_session, UUID(bid))
    assert not report.ok
    assert report.problem == "sequence_gap"
    assert report.broken_seq == seq


def test_removed_tail_is_caught_by_an_anchor(drawer, db_session):
    bid, rows = _chain(db_session, drawer)
    tail_seq = rows[-1].seq
    anchor = audit_anchor.anchor_business(db_session, UUID(bid))
    assert anchor.head_seq == tail_seq
    db_session.commit()

    _allow_tampering(db_session)
    db_session.execute(text("DELETE FROM audit_logs WHERE business_id = :b AND seq = :s"),
                       {"b": bid, "s": tail_seq})
    db_session.expire_all()

    report = audit.verify_chain(db_session, UUID(bid))
    assert not report.ok
    assert report.problem == "truncated"
    assert report.broken_seq == tail_seq


def test_anchor_catches_a_fully_recomputed_chain(drawer, db_session):
    bid, rows = _chain(db_session, drawer)
    a, b, c = rows
    tail_seq = c.seq
    audit_anchor.anchor_business(db_session, UUID(bid))
    db_session.commit()

    _allow_tampering(db_session)
    b.after_state = {"n": 222}
    prev = a.hash
    for row in (b, c):
        row.prev_hash = prev
        row.hash = audit.entry_hash(row)
        prev = row.hash
    db_session.flush()
    db_session.expire_all()

    report = audit.verify_chain(db_session, UUID(bid))
    assert not report.ok
    assert report.problem == "anchor_mismatch"
    assert report.broken_seq == tail_seq


def test_anchor_is_created_once_per_head(drawer, db_session):
    bid, rows = _chain(db_session, drawer)
    first = audit_anchor.anchor_business(db_session, UUID(bid))
    assert first is not None
    assert audit_anchor.anchor_business(db_session, UUID(bid)) is None

    _add(db_session, bid, drawer, 99)
    second = audit_anchor.anchor_business(db_session, UUID(bid))
    assert second.head_seq == first.head_seq + 1


def test_broken_chain_is_not_anchored(drawer, db_session):
    bid, rows = _chain(db_session, drawer)
    _allow_tampering(db_session)
    db_session.execute(
        text("UPDATE audit_logs SET after_state = CAST(:v AS jsonb) "
             "WHERE business_id = :b AND entity_id = '2'"),
        {"v": '{"n": 999}', "b": bid},
    )
    db_session.expire_all()

    assert audit_anchor.anchor_business(db_session, UUID(bid)) is None
    assert db_session.query(AuditAnchor).filter(AuditAnchor.business_id == UUID(bid)).count() == 0


def test_anchors_are_written_to_a_file(drawer, db_session, tmp_path):
    bid, rows = _chain(db_session, drawer)
    anchors = audit_anchor.anchor_all(db_session)
    path = audit_anchor.write_anchor_file(anchors, tmp_path)

    lines = [json.loads(line) for line in path.read_text().strip().splitlines()]
    assert any(item["business_id"] == bid and item["head_seq"] == rows[-1].seq for item in lines)


def test_anchor_rows_cannot_be_changed(drawer, db_session):
    import pytest
    from sqlalchemy.exc import DBAPIError

    bid, rows = _chain(db_session, drawer)
    audit_anchor.anchor_business(db_session, UUID(bid))
    db_session.commit()
    with pytest.raises(DBAPIError):
        db_session.execute(text("DELETE FROM audit_anchors"))
    db_session.rollback()


def test_verify_endpoint_for_the_owner(drawer):
    bid = business_id(drawer)
    res = client.get(f"/businesses/{bid}/audit/verify", headers=auth_header(drawer))
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["entries_checked"] >= 1


def test_verify_endpoint_permissions(drawer):
    bid = business_id(drawer)
    staff = join_business(drawer, "staff")
    stranger = register_user(random_phone())

    assert client.get(f"/businesses/{bid}/audit/verify", headers=auth_header(staff)).status_code == 403
    assert client.get(f"/businesses/{bid}/audit/verify", headers=auth_header(stranger)).status_code == 404