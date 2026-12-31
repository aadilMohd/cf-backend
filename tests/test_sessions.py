from conftest import client, random_phone, register_user, auth_header
from datetime import datetime, timedelta, timezone
import jwt
from app.core.config import settings


def test_verify_returns_refresh_token():
    user = register_user(random_phone())
    assert user["refresh_token"]


def test_refresh_rotates_the_token():
    user = register_user(random_phone())
    res = client.post("/auth/refresh", json={"refresh_token": user["refresh_token"]})
    assert res.status_code == 200
    body = res.json()
    assert body["refresh_token"] != user["refresh_token"]

    check = client.get("/users/search", params={"phone": user["phone"]},
                       headers={"Authorization": f"Bearer {body['access_token']}"})
    assert check.status_code == 200


def test_reusing_an_old_refresh_token_revokes_the_session():
    user = register_user(random_phone())
    first = client.post("/auth/refresh", json={"refresh_token": user["refresh_token"]}).json()

    replay = client.post("/auth/refresh", json={"refresh_token": user["refresh_token"]})
    assert replay.status_code == 401

    # the session is now dead, so even the newest token no longer works
    after = client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert after.status_code == 401


def test_garbage_refresh_token_rejected():
    res = client.post("/auth/refresh", json={"refresh_token": "nope"})
    assert res.status_code == 401
    
def _own(user):
    return client.get("/users/search", params={"phone": user["phone"]}, headers=auth_header(user))


def test_logout_kills_access_and_refresh_tokens():
    user = register_user(random_phone())
    assert _own(user).status_code == 200

    assert client.post("/auth/logout", headers=auth_header(user)).status_code == 200

    assert _own(user).status_code == 401
    again = client.post("/auth/refresh", json={"refresh_token": user["refresh_token"]})
    assert again.status_code == 401


def test_session_list_marks_the_current_one():
    phone = random_phone()
    register_user(phone)
    second = register_user(phone)

    res = client.get("/auth/sessions", headers=auth_header(second))
    assert res.status_code == 200
    sessions = res.json()
    assert len(sessions) == 2
    assert sum(1 for s in sessions if s["current"]) == 1


def test_revoke_another_session():
    phone = random_phone()
    first = register_user(phone)
    second = register_user(phone)

    sessions = client.get("/auth/sessions", headers=auth_header(second)).json()
    other = next(s for s in sessions if not s["current"])
    assert client.delete(f"/auth/sessions/{other['id']}", headers=auth_header(second)).status_code == 200

    assert _own(first).status_code == 401
    assert _own(second).status_code == 200


def test_cannot_revoke_someone_elses_session():
    mine = register_user(random_phone())
    stranger = register_user(random_phone())
    sid = client.get("/auth/sessions", headers=auth_header(mine)).json()[0]["id"]

    res = client.delete(f"/auth/sessions/{sid}", headers=auth_header(stranger))
    assert res.status_code == 404
    assert _own(mine).status_code == 200


def test_logout_all_revokes_every_session():
    phone = random_phone()
    first = register_user(phone)
    second = register_user(phone)

    assert client.post("/auth/logout-all", headers=auth_header(second)).status_code == 200
    assert _own(first).status_code == 401
    assert _own(second).status_code == 401


def test_token_without_a_session_is_rejected():
    user = register_user(random_phone())
    legacy = jwt.encode(
        {"sub": user["user_id"], "exp": datetime.now(timezone.utc) + timedelta(days=1)},
        settings.jwt_secret,
        algorithm="HS256",
    )
    res = client.get("/users/search", params={"phone": user["phone"]},
                     headers={"Authorization": f"Bearer {legacy}"})
    assert res.status_code == 401