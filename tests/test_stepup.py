import pytest

from conftest import client, auth_header, random_phone, register_user
from test_cheques import create_cheque
from app.core.config import settings


@pytest.fixture(autouse=True)
def step_up_on(monkeypatch):
    monkeypatch.setattr(settings, "step_up_required", True)


def do_reauth(user, headers=None):
    req = client.post("/auth/otp/request", json={"phone_number": user["phone"]}).json()
    return client.post(
        "/auth/reauth",
        json={"session_token": req["session_token"], "code": "123456"},
        headers=headers or auth_header(user),
    )


def _draft(drawer):
    payee = register_user(random_phone())
    return create_cheque(drawer, payee["phone"]).json()


def test_cancel_without_reauth_is_blocked(drawer):
    cheque = _draft(drawer)
    res = client.post(f"/cheques/{cheque['id']}/cancel", json={}, headers=auth_header(drawer))
    assert res.status_code == 403
    assert res.json()["detail"] == "reauth_required"


def test_cancel_with_reauth_token_works(drawer):
    cheque = _draft(drawer)
    token = do_reauth(drawer).json()["reauth_token"]
    res = client.post(f"/cheques/{cheque['id']}/cancel", json={},
                      headers={**auth_header(drawer), "X-Reauth-Token": token})
    assert res.status_code == 200


def test_sign_requires_reauth(drawer):
    cheque = _draft(drawer)
    res = client.post(f"/cheques/{cheque['id']}/sign", json={"signature_hex": "00"},
                      headers=auth_header(drawer))
    assert res.status_code == 403


def test_reauth_with_someone_elses_code_rejected(drawer):
    other = register_user(random_phone())
    req = client.post("/auth/otp/request", json={"phone_number": other["phone"]}).json()
    res = client.post("/auth/reauth",
                      json={"session_token": req["session_token"], "code": "123456"},
                      headers=auth_header(drawer))
    assert res.status_code == 400


def test_expired_reauth_token_rejected(drawer, monkeypatch):
    monkeypatch.setattr(settings, "reauth_ttl_seconds", -1)
    cheque = _draft(drawer)
    token = do_reauth(drawer).json()["reauth_token"]
    res = client.post(f"/cheques/{cheque['id']}/cancel", json={},
                      headers={**auth_header(drawer), "X-Reauth-Token": token})
    assert res.status_code == 403


def test_reauth_token_is_bound_to_its_session():
    phone = random_phone()
    first = register_user(phone)
    second = register_user(phone)
    cheque = _draft(first)

    token = do_reauth(first).json()["reauth_token"]
    res = client.post(f"/cheques/{cheque['id']}/cancel", json={},
                      headers={**auth_header(second), "X-Reauth-Token": token})
    assert res.status_code == 403


def test_reauth_token_cannot_be_used_as_an_access_token(drawer):
    token = do_reauth(drawer).json()["reauth_token"]
    res = client.get("/users/search", params={"phone": drawer["phone"]},
                     headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 401