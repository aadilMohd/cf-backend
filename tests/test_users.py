from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from conftest import client, auth_header


def test_search_requires_auth():
    res = client.get("/users/search?phone=+919999999999")
    assert res.status_code in (401, 403)


def test_search_finds_registered_user(drawer, payee):
    res = client.get("/users/search", params={"phone": payee["phone"]}, headers=auth_header(drawer))
    assert res.status_code == 200
    assert res.json()["id"] == payee["user_id"]


def test_search_unregistered_number_404s(drawer):
    res = client.get("/users/search?phone=+911111111199", headers=auth_header(drawer))
    assert res.status_code == 404


def test_upload_public_key_twice_is_ok(signed_up_drawer_with_key):
    # the fixture already uploaded once; a second upload replaces the key
    res = client.put(
        "/users/me/public-key",
        json={"public_key_pem": signed_up_drawer_with_key["public_key_pem"]},
        headers=auth_header(signed_up_drawer_with_key),
    )
    assert res.status_code == 200


def test_upload_rejects_non_ed25519_key(drawer):
    pem = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    res = client.put("/users/me/public-key", json={"public_key_pem": pem},
                     headers=auth_header(drawer))
    assert res.status_code == 400


def test_upload_rejects_garbage_pem(drawer):
    res = client.put("/users/me/public-key", json={"public_key_pem": "not a key"},
                     headers=auth_header(drawer))
    assert res.status_code == 400