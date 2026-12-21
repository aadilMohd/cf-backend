import os

# Must be set before app code is imported, so tests never touch the dev DB.
os.environ["DATABASE_URL"] = "postgresql://postgres:postgres@127.0.0.1:5432/chequeflow_test"
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("OTP_PROVIDER_API_KEY", "test")
os.environ["ENVIRONMENT"] = "test"
os.environ["OTP_RESEND_COOLDOWN_SECONDS"] = "0"
os.environ["STEP_UP_REQUIRED"] = "false"
os.environ["RATE_LIMIT_ENABLED"] = "false"

import uuid

import pytest
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.database import engine
from app.main import app
from app.security import get_db

client = TestClient(app)


@pytest.fixture(scope="session", autouse=True)
def _migrate_test_db():
    """Bring the test database to the latest schema once per test run."""
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def _db_rollback():
    """Run every test inside a transaction that is rolled back afterwards.
    Route-level db.commit() only releases a savepoint."""
    conn = engine.connect()
    trans = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    yield
    session.close()
    trans.rollback()
    conn.close()
    app.dependency_overrides.clear()


def random_phone():
    """Generates a unique fake Indian-format phone number per test."""
    return "+91" + str(uuid.uuid4().int)[:10]


def register_user(phone: str):
    """Runs a phone number through the real OTP request/verify flow.
    Relies on the hardcoded dev OTP code '123456' — update here if
    USE_REAL_OTP is ever flipped on for this test environment."""
    req = client.post("/auth/otp/request", json={"phone_number": phone})
    assert req.status_code == 200
    session_token = req.json()["session_token"]

    verify = client.post("/auth/otp/verify", json={
        "session_token": session_token,
        "code": "123456",
    })
    assert verify.status_code == 200
    data = verify.json()
    return {
        "phone": phone,
        "access_token": data["access_token"],
        "user_id": data["user_id"],
        "is_new_user": data["is_new_user"],
        "refresh_token": data["refresh_token"],
    }


def auth_header(user):
    return {"Authorization": f"Bearer {user['access_token']}"}


@pytest.fixture
def drawer():
    """A fresh registered user acting as the cheque drawer."""
    return register_user(random_phone())


@pytest.fixture
def payee():
    """A fresh registered user acting as the cheque payee."""
    return register_user(random_phone())


@pytest.fixture
def keypair():
    """A real Ed25519 keypair for signing tests."""
    private_key = Ed25519PrivateKey.generate()
    pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return {"private_key": private_key, "public_key_pem": pem}


@pytest.fixture
def signed_up_drawer_with_key(drawer, keypair):
    """A drawer with a public key already uploaded — the common
    precondition for every signing test."""
    res = client.put(
        "/users/me/public-key",
        json={"public_key_pem": keypair["public_key_pem"]},
        headers=auth_header(drawer),
    )
    assert res.status_code == 200
    return {**drawer, **keypair}

@pytest.fixture(autouse=True)
def _no_sms(monkeypatch):
    async def fake_sms(phone, message):
        return True

    monkeypatch.setattr("app.routers.invites.send_sms", fake_sms)
    monkeypatch.setattr("app.routers.members.send_sms", fake_sms)


def business_id(user):
    return client.get("/businesses/me", headers=auth_header(user)).json()[0]["id"]


def second_business(user, name="Second Co"):
    res = client.post("/businesses", json={"legal_name": name}, headers=auth_header(user))
    assert res.status_code == 201
    return res.json()["id"]


def join_business(owner, role):
    """A new user joins the owner's first business with the given role."""
    member = register_user(random_phone())
    bid = business_id(owner)
    inv = client.post(f"/businesses/{bid}/members/invite",
                      json={"phone_number": member["phone"], "role": role},
                      headers=auth_header(owner)).json()
    res = client.post(f"/member-invites/{inv['id']}/accept", headers=auth_header(member))
    assert res.status_code == 200
    return member