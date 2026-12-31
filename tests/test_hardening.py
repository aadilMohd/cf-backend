from datetime import date, datetime, timedelta

import pytest
from pydantic import ValidationError

from conftest import client, auth_header, random_phone, register_user
from test_cheques import create_cheque
from app.core import ratelimit
from app.core.config import Settings, settings

BASE = dict(database_url="postgresql://x:x@127.0.0.1/x", otp_provider_api_key="x")


def test_unsafe_settings_rejected_in_production():
    with pytest.raises(ValidationError):
        Settings(jwt_secret="short", environment="production", step_up_required=True,
                 cors_origins="https://app.example.com", _env_file=None, **BASE)


def test_safe_settings_accepted_in_production():
    s = Settings(jwt_secret="x" * 40, environment="production", step_up_required=True,
                 cors_origins="https://app.example.com", _env_file=None, **BASE)
    assert s.cors_origin_list == ["https://app.example.com"]


def test_short_secret_is_fine_in_dev():
    Settings(jwt_secret="short", environment="dev", _env_file=None, **BASE)


def test_otp_request_is_rate_limited(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    ratelimit.reset()
    codes = [
        client.post("/auth/otp/request", json={"phone_number": random_phone()}).status_code
        for _ in range(11)
    ]
    ratelimit.reset()
    assert codes[:10] == [200] * 10
    assert codes[10] == 429


def test_errors_carry_a_code(drawer):
    missing = client.get("/cheques/00000000-0000-0000-0000-000000000000", headers=auth_header(drawer))
    assert missing.status_code == 404
    assert missing.json()["code"] == "http_404"

    bad = client.post("/businesses", json={"legal_name": "X Co", "gstin": "nope"},
                      headers=auth_header(drawer))
    assert bad.status_code == 422
    assert bad.json()["code"] == "validation_error"


def test_reauth_error_code_is_machine_readable(drawer, monkeypatch):
    monkeypatch.setattr(settings, "step_up_required", True)
    payee = register_user(random_phone())
    cheque = create_cheque(drawer, payee["phone"]).json()
    res = client.post(f"/cheques/{cheque['id']}/cancel", json={}, headers=auth_header(drawer))
    assert res.status_code == 403
    assert res.json()["code"] == "reauth_required"


def test_cors_allows_local_dev_but_not_other_origins():
    headers = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization"}
    ok = client.options("/auth/otp/request", headers={**headers, "Origin": "http://localhost:5173"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"

    bad = client.options("/auth/otp/request", headers={**headers, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_timestamps_are_timezone_aware(drawer, payee):
    cheque = create_cheque(drawer, payee["phone"]).json()
    detail = client.get(f"/cheques/{cheque['id']}", headers=auth_header(drawer)).json()
    stamp = datetime.fromisoformat(detail["created_at"].replace("Z", "+00:00"))
    assert stamp.utcoffset() is not None
    assert detail["transitions"][0]["created_at"].endswith(("Z", "+00:00"))