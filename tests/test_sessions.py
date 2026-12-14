from conftest import client, random_phone, register_user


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