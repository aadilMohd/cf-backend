from uuid import UUID

from conftest import auth_header, business_id, client, join_business, random_phone, register_user
from test_cheques import create_cheque
from app.services.audit import audit
from app.models.models import AuditLog


def entries(db, bid):
    return (
        db.query(AuditLog).filter(AuditLog.business_id == UUID(bid))
        .order_by(AuditLog.seq).all()
    )


def actions(db, bid):
    return [e.action for e in entries(db, bid)]


def assert_chain_valid(db, bid):
    prev = audit.GENESIS_HASH
    for e in entries(db, bid):
        assert e.prev_hash == prev
        assert audit.entry_hash(e) == e.hash
        prev = e.hash


def test_personal_business_creation_is_audited(db_session):
    user = register_user(random_phone())
    assert actions(db_session, business_id(user)) == ["business.create_personal"]


def test_cheque_lifecycle_is_audited(drawer, payee, db_session):
    bid = business_id(drawer)
    cheque = create_cheque(drawer, payee["phone"]).json()
    res = client.post(f"/cheques/{cheque['id']}/cancel", json={"reason": "typo"},
                      headers=auth_header(drawer))
    assert res.status_code == 200

    assert actions(db_session, bid) == [
        "business.create_personal", "cheque.create", "cheque.cancelled",
    ]
    last = entries(db_session, bid)[-1]
    assert last.before_state == {"state": "draft"}
    assert last.after_state == {"state": "cancelled", "reason": "typo"}
    assert last.entity_id == cheque["id"]
    assert_chain_valid(db_session, bid)


def test_failed_transition_leaves_no_audit_entry(drawer, payee, db_session):
    bid = business_id(drawer)
    cheque = create_cheque(drawer, payee["phone"]).json()
    client.post(f"/cheques/{cheque['id']}/cancel", json={}, headers=auth_header(drawer))
    count = len(entries(db_session, bid))

    again = client.post(f"/cheques/{cheque['id']}/cancel", json={}, headers=auth_header(drawer))
    assert again.status_code == 400
    assert len(entries(db_session, bid)) == count


def test_business_update_records_only_changed_fields(drawer, db_session):
    bid = business_id(drawer)
    res = client.patch(f"/businesses/{bid}", json={"trade_name": "TT"}, headers=auth_header(drawer))
    assert res.status_code == 200

    last = entries(db_session, bid)[-1]
    assert last.action == "business.update"
    assert last.before_state == {"trade_name": None}
    assert last.after_state == {"trade_name": "TT"}


def test_member_events_are_audited_without_phone_numbers(drawer, db_session):
    bid = business_id(drawer)
    member = join_business(drawer, "staff")
    client.patch(f"/businesses/{bid}/members/{member['user_id']}", json={"role": "manager"},
                 headers=auth_header(drawer))

    acts = actions(db_session, bid)
    for expected in ("member.invite", "member.join", "member.role_change"):
        assert expected in acts
    for e in entries(db_session, bid):
        assert member["phone"] not in f"{e.before_state}{e.after_state}"
    assert_chain_valid(db_session, bid)