from datetime import timedelta

import jwt
import pytest

from app.core.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.core.time import utcnow


def test_password_hash_is_argon2id_and_not_plaintext():
    h = hash_password("Secret123")
    assert h.startswith("$argon2id$")
    assert "Secret123" not in h


def test_same_password_gets_different_salts():
    assert hash_password("Secret123") != hash_password("Secret123")


def test_verify_password():
    h = hash_password("Secret123")
    assert verify_password("Secret123", h)
    assert not verify_password("secret123", h)
    assert not verify_password("Secret123", None)
    assert not verify_password("Secret123", "not-a-hash")


def test_access_token_roundtrip(settings):
    token, lifetime = create_access_token(user_id="abc", account_type="guardian", settings=settings)
    assert lifetime == settings.access_token_minutes * 60
    payload = decode_access_token(token, settings)
    assert payload["sub"] == "abc"
    assert payload["role"] == "guardian"


def test_expired_token_rejected(settings):
    now = utcnow()
    token = jwt.encode(
        {"sub": "abc", "type": "access", "iat": now - timedelta(hours=1), "exp": now - timedelta(minutes=1)},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(TokenError, match="expired"):
        decode_access_token(token, settings)


def test_wrong_secret_rejected(settings):
    now = utcnow()
    token = jwt.encode(
        {"sub": "abc", "type": "access", "iat": now, "exp": now + timedelta(minutes=5)},
        "x" * 48,
        algorithm="HS256",
    )
    with pytest.raises(TokenError):
        decode_access_token(token, settings)


def test_wrong_token_type_rejected(settings):
    now = utcnow()
    token = jwt.encode(
        {"sub": "abc", "type": "refresh", "iat": now, "exp": now + timedelta(minutes=5)},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(TokenError, match="type"):
        decode_access_token(token, settings)


def test_alg_none_rejected(settings):
    now = utcnow()
    token = jwt.encode(
        {"sub": "abc", "type": "access", "iat": now, "exp": now + timedelta(minutes=5)},
        None,
        algorithm="none",
    )
    with pytest.raises(TokenError):
        decode_access_token(token, settings)


def test_hash_token_is_deterministic_sha256():
    assert hash_token("abc") == hash_token("abc")
    assert len(hash_token("abc")) == 64


def test_placeholder_secret_refused(monkeypatch):
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(ValidationError):
        Settings(mongodb_uri="mongodb://x", jwt_secret="change-me-generate-a-long-random-secret")
    with pytest.raises(ValidationError):
        Settings(mongodb_uri="mongodb://x", jwt_secret="too-short")


def test_production_requires_secure_cookie():
    from app.config import Settings

    s = Settings(mongodb_uri="mongodb://x", jwt_secret="y" * 40, app_env="production", cookie_secure=False)
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        s.validate_for_production()
