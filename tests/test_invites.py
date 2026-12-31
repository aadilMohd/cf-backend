from conftest import client, auth_header, random_phone
from test_cheques import create_cheque


def test_invite_sent_then_rate_limited(drawer, monkeypatch):
    sent = []

    async def fake_sms(phone, message):
        sent.append((phone, message))
        return True

    monkeypatch.setattr("app.api.routers.invites.send_sms", fake_sms)

    cheque = create_cheque(drawer, random_phone()).json()
    body = {"cheque_id": cheque["id"]}

    first = client.post("/invites", json=body, headers=auth_header(drawer))
    assert first.status_code == 200
    assert len(sent) == 1
    assert "chequeflow://claim" in sent[0][1]

    second = client.post("/invites", json=body, headers=auth_header(drawer))
    assert second.status_code == 429
    assert len(sent) == 1


def test_invite_only_by_drawer(drawer, payee):
    cheque = create_cheque(drawer, random_phone()).json()
    res = client.post("/invites", json={"cheque_id": cheque["id"]}, headers=auth_header(payee))
    assert res.status_code == 403


def test_invite_rejected_when_payee_already_registered(drawer, payee):
    cheque = create_cheque(drawer, payee["phone"]).json()   # payee exists, so draft
    res = client.post("/invites", json={"cheque_id": cheque["id"]}, headers=auth_header(drawer))
    assert res.status_code == 400