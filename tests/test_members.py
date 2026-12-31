import pytest

from conftest import client, auth_header, random_phone, register_user
from app.core.config import settings


@pytest.fixture(autouse=True)
def stub_sms(monkeypatch):
    sent = []

    async def fake_sms(phone, message):
        sent.append((phone, message))
        return True

    monkeypatch.setattr("app.api.routers.members.send_sms", fake_sms)
    return sent


def business_id(user):
    return client.get("/businesses/me", headers=auth_header(user)).json()[0]["id"]


def invite(owner, phone, role):
    return client.post(f"/businesses/{business_id(owner)}/members/invite",
                       json={"phone_number": phone, "role": role}, headers=auth_header(owner))


def join(owner, role):
    member = register_user(random_phone())
    inv = invite(owner, member["phone"], role).json()
    res = client.post(f"/member-invites/{inv['id']}/accept", headers=auth_header(member))
    assert res.status_code == 200
    return member


def test_invite_accept_and_access(stub_sms):
    owner = register_user(random_phone())
    bid = business_id(owner)
    member = register_user(random_phone())

    assert invite(owner, member["phone"], "accountant").status_code == 201
    assert "chequeflow://join" in stub_sms[0][1]

    pending = client.get("/member-invites/me", headers=auth_header(member)).json()
    assert len(pending) == 1 and pending[0]["role"] == "accountant"

    ok = client.post(f"/member-invites/{pending[0]['id']}/accept", headers=auth_header(member))
    assert ok.status_code == 200

    assert client.get(f"/businesses/{bid}", headers=auth_header(member)).status_code == 200
    edit = client.patch(f"/businesses/{bid}", json={"trade_name": "X"}, headers=auth_header(member))
    assert edit.status_code == 403


def test_invite_for_unregistered_phone_waits_for_signup():
    owner = register_user(random_phone())
    phone = random_phone()
    assert invite(owner, phone, "staff").status_code == 201

    newcomer = register_user(phone)
    pending = client.get("/member-invites/me", headers=auth_header(newcomer)).json()
    assert len(pending) == 1


def test_only_owner_can_invite():
    owner = register_user(random_phone())
    bid = business_id(owner)
    manager = join(owner, "manager")
    res = client.post(f"/businesses/{bid}/members/invite",
                      json={"phone_number": random_phone(), "role": "staff"},
                      headers=auth_header(manager))
    assert res.status_code == 403


def test_member_list_visibility():
    owner = register_user(random_phone())
    bid = business_id(owner)
    manager = join(owner, "manager")
    staff = join(owner, "staff")
    stranger = register_user(random_phone())

    assert client.get(f"/businesses/{bid}/members", headers=auth_header(manager)).status_code == 200
    assert client.get(f"/businesses/{bid}/members", headers=auth_header(staff)).status_code == 403
    assert client.get(f"/businesses/{bid}/members", headers=auth_header(stranger)).status_code == 404


def test_wrong_user_cannot_accept():
    owner = register_user(random_phone())
    invitee = register_user(random_phone())
    other = register_user(random_phone())
    inv = invite(owner, invitee["phone"], "staff").json()
    res = client.post(f"/member-invites/{inv['id']}/accept", headers=auth_header(other))
    assert res.status_code == 404


def test_cannot_invite_self_or_existing_member():
    owner = register_user(random_phone())
    assert invite(owner, owner["phone"], "staff").status_code == 400
    accountant = join(owner, "accountant")
    assert invite(owner, accountant["phone"], "staff").status_code == 409


def test_reinvite_updates_the_pending_invite():
    owner = register_user(random_phone())
    bid = business_id(owner)
    phone = random_phone()
    invite(owner, phone, "staff")
    invite(owner, phone, "manager")
    pending = client.get(f"/businesses/{bid}/member-invites", headers=auth_header(owner)).json()
    assert len(pending) == 1
    assert pending[0]["role"] == "manager"


def test_expired_invite_cannot_be_accepted(monkeypatch):
    monkeypatch.setattr(settings, "member_invite_ttl_days", -1)
    owner = register_user(random_phone())
    invitee = register_user(random_phone())
    inv = invite(owner, invitee["phone"], "staff").json()
    res = client.post(f"/member-invites/{inv['id']}/accept", headers=auth_header(invitee))
    assert res.status_code == 404


def test_role_change_and_last_owner_rule():
    owner = register_user(random_phone())
    bid = business_id(owner)
    staff = join(owner, "staff")

    res = client.patch(f"/businesses/{bid}/members/{staff['user_id']}",
                       json={"role": "manager"}, headers=auth_header(owner))
    assert res.status_code == 200 and res.json()["role"] == "manager"

    demote_self = client.patch(f"/businesses/{bid}/members/{owner['user_id']}",
                               json={"role": "staff"}, headers=auth_header(owner))
    assert demote_self.status_code == 409

    client.patch(f"/businesses/{bid}/members/{staff['user_id']}",
                 json={"role": "owner"}, headers=auth_header(owner))
    demote_again = client.patch(f"/businesses/{bid}/members/{owner['user_id']}",
                                json={"role": "manager"}, headers=auth_header(owner))
    assert demote_again.status_code == 200


def test_owner_can_deactivate_a_member():
    owner = register_user(random_phone())
    bid = business_id(owner)
    accountant = join(owner, "accountant")

    res = client.delete(f"/businesses/{bid}/members/{accountant['user_id']}",
                        headers=auth_header(owner))
    assert res.status_code == 200
    assert client.get(f"/businesses/{bid}", headers=auth_header(accountant)).status_code == 404

    active = client.get(f"/businesses/{bid}/members", headers=auth_header(owner)).json()
    assert all(m["user_id"] != accountant["user_id"] for m in active)


def test_member_can_leave_but_last_owner_cannot():
    owner = register_user(random_phone())
    bid = business_id(owner)
    staff = join(owner, "staff")

    leave = client.delete(f"/businesses/{bid}/members/{staff['user_id']}", headers=auth_header(staff))
    assert leave.status_code == 200

    owner_leave = client.delete(f"/businesses/{bid}/members/{owner['user_id']}",
                                headers=auth_header(owner))
    assert owner_leave.status_code == 409