from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from conftest import business_id, second_business
from app import audit


def _add(db, bid, actor, n):
    return audit.record(
        db, business_id=UUID(bid), actor_id=UUID(actor["user_id"]),
        action="test.event", entity_type="thing", entity_id=str(n), after={"n": n},
    )


def test_entries_form_a_hash_chain(drawer, db_session):
    bid = business_id(drawer)
    a, b, c = (_add(db_session, bid, drawer, n) for n in (1, 2, 3))

    assert [a.seq, b.seq, c.seq] == [1, 2, 3]
    assert a.prev_hash == audit.GENESIS_HASH
    assert b.prev_hash == a.hash
    assert c.prev_hash == b.hash
    assert len({a.hash, b.hash, c.hash}) == 3


def test_stored_entries_recompute_to_their_hash(drawer, db_session):
    bid = business_id(drawer)
    entry = _add(db_session, bid, drawer, 1)
    db_session.commit()
    db_session.refresh(entry)
    assert audit.entry_hash(entry) == entry.hash


def test_changing_content_changes_the_hash(drawer, db_session):
    bid = business_id(drawer)
    entry = _add(db_session, bid, drawer, 1)
    original = entry.hash
    entry.after_state = {"n": 999}  # in memory only, not saved
    assert audit.entry_hash(entry) != original
    db_session.expunge(entry)


def test_each_business_has_its_own_chain(drawer, db_session):
    first = business_id(drawer)
    second = second_business(drawer)
    a = _add(db_session, first, drawer, 1)
    b = _add(db_session, second, drawer, 1)
    assert a.seq == 1 and b.seq == 1
    assert b.prev_hash == audit.GENESIS_HASH


def test_audit_rows_cannot_be_updated_or_deleted(drawer, db_session):
    bid = business_id(drawer)
    _add(db_session, bid, drawer, 1)
    db_session.commit()

    with pytest.raises(DBAPIError):
        db_session.execute(text("UPDATE audit_logs SET action = 'tampered'"))
    db_session.rollback()

    with pytest.raises(DBAPIError):
        db_session.execute(text("DELETE FROM audit_logs"))
    db_session.rollback()