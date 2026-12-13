from conftest import client, random_phone, register_user
from app.config import settings


def _request(phone):
    return client.post("/auth/otp/request", json={"phone_number": phone})


def test_code_cannot_be_reused():
    res = _request(random_phone()).json()
    ok = client.post("/auth/otp/verify", json={"session_token": res["session_token"], "code": "123456"})
    assert ok.status_code == 200
    again = client.post("/auth/otp/verify", json={"session_token": res["session_token"], "code": "123456"})
    assert again.status_code == 400


def test_wrong_code_rejected():
    res = _request(random_phone()).json()
    bad = client.post("/auth/otp/verify", json={"session_token": res["session_token"], "code": "000000"})
    assert bad.status_code == 400


def test_too_many_attempts_locks_the_code():
    res = _request(random_phone()).json()
    for _ in range(settings.otp_max_attempts):
        client.post("/auth/otp/verify", json={"session_token": res["session_token"], "code": "000000"})
    locked = client.post("/auth/otp/verify", json={"session_token": res["session_token"], "code": "123456"})
    assert locked.status_code == 429


def test_expired_code_rejected(monkeypatch):
    monkeypatch.setattr(settings, "otp_ttl_seconds", -1)
    res = _request(random_phone()).json()
    late = client.post("/auth/otp/verify", json={"session_token": res["session_token"], "code": "123456"})
    assert late.status_code == 400


def test_resend_cooldown(monkeypatch):
    monkeypatch.setattr(settings, "otp_resend_cooldown_seconds", 60)
    phone = random_phone()
    assert _request(phone).status_code == 200
    assert _request(phone).status_code == 429