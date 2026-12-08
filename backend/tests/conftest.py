"""Test fixtures.

Tests use a real MongoDB server (default: local mongodb://127.0.0.1:27017) and a
separate database `ehm_test` that is dropped before and after each test.
Override with TEST_MONGODB_URI if needed. Never point this at production data.
"""

import os
import secrets

# Must be set before app modules read settings. Env vars take precedence over .env.
os.environ["APP_ENV"] = "test"
os.environ["MONGODB_URI"] = os.environ.get("TEST_MONGODB_URI", "mongodb://127.0.0.1:27017")
os.environ["MONGODB_DB"] = "ehm_test"
os.environ["JWT_SECRET"] = secrets.token_urlsafe(48)
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["COOKIE_SECURE"] = "false"

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import close_db, init_db  # noqa: E402
from app.main import create_app  # noqa: E402

PASSWORD = "Str0ngPassw0rd"


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
async def db(settings):
    client = await init_db(settings)
    await client.drop_database(settings.mongodb_db)
    # Re-create indexes (unique email etc.) after the drop
    await init_db(settings)
    yield
    await client.drop_database(settings.mongodb_db)
    await close_db()


@pytest.fixture
def app(settings):
    return create_app(settings, connect_db=False)


@pytest.fixture
async def client(app, db):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


def user_payload(account_type: str = "caretaker", email: str | None = None, **overrides):
    data = {
        "name": f"Test {account_type.title()}",
        "email": email or f"{account_type}-{secrets.token_hex(4)}@example.com",
        "password": PASSWORD,
        "account_type": account_type,
    }
    data.update(overrides)
    return data


@pytest.fixture
def register(client):
    """Register a user; return (payload, response_json)."""

    async def _register(account_type: str = "caretaker", **overrides):
        payload = user_payload(account_type, **overrides)
        resp = await client.post("/api/auth/register", json=payload)
        assert resp.status_code == 201, resp.text
        return payload, resp.json()

    return _register


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def account(register):
    """Register a user and return an object with .headers, .id, .email."""

    class Account:
        def __init__(self, payload, data):
            self.email = payload["email"]
            self.id = data["user"]["id"]
            self.headers = bearer(data["access_token"])

    async def _account(account_type: str = "caretaker", **overrides):
        payload, data = await register(account_type, **overrides)
        return Account(payload, data)

    return _account


def patient_payload(**overrides):
    data = {
        "full_name": "Radha Krishnan",
        "date_of_birth": "1952-04-10",
        "phone": "+91 98400 11223",
        "address": "12 Gandhi Road, Chennai",
        "emergency_contact": {"name": "Vijay Krishnan", "relationship": "Son", "phone": "+91 98406 12345"},
    }
    data.update(overrides)
    return data


@pytest.fixture
def make_patient(client):
    async def _make(caretaker, **overrides):
        r = await client.post("/api/patients", json=patient_payload(**overrides), headers=caretaker.headers)
        assert r.status_code == 201, r.text
        return r.json()

    return _make
