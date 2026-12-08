from app.models.auth_session import AuthSession
from app.models.user import User
from tests.conftest import PASSWORD, bearer, user_payload


async def test_register_creates_user_with_hashed_password(client, settings):
    payload = user_payload("caretaker", email="Radha.Care@Example.com", name="  Radha   K  ")
    resp = await client.post("/api/auth/register", json=payload)
    assert resp.status_code == 201
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == "radha.care@example.com"  # normalised
    assert body["user"]["name"] == "Radha K"
    assert body["user"]["account_type"] == "caretaker"
    assert "password" not in body["user"] and "password_hash" not in body["user"]

    user = await User.find_one(User.email == "radha.care@example.com")
    assert user is not None
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash

    # Raw document in MongoDB has no plain password field anywhere
    raw = await User.get_pymongo_collection().find_one({"email": "radha.care@example.com"})
    assert "password" not in raw
    assert PASSWORD not in str(raw)

    cookie = resp.headers["set-cookie"]
    assert settings.refresh_cookie_name in cookie
    assert "HttpOnly" in cookie
    assert "Path=/api/auth" in cookie


async def test_register_duplicate_email_case_insensitive(client, register):
    await register("guardian", email="dup@example.com")
    resp = await client.post("/api/auth/register", json=user_payload("guardian", email="DUP@example.com"))
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "email_taken"


async def test_register_validation_does_not_echo_password(client):
    resp = await client.post(
        "/api/auth/register",
        json=user_payload("caretaker", password="onlyletters", email="not-an-email"),
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"]["code"] == "validation_error"
    fields = {d["field"] for d in body["error"]["details"]}
    assert {"email", "password"} <= fields
    assert "onlyletters" not in resp.text


async def test_register_rejects_unknown_role_and_extra_fields(client):
    resp = await client.post("/api/auth/register", json=user_payload("admin"))
    assert resp.status_code == 422
    resp = await client.post("/api/auth/register", json=user_payload("caretaker", is_active=False))
    assert resp.status_code == 422


async def test_register_rejects_bad_phone(client):
    resp = await client.post("/api/auth/register", json=user_payload("guardian", phone="call me"))
    assert resp.status_code == 422
    resp = await client.post("/api/auth/register", json=user_payload("guardian", phone="+91 98400 11223"))
    assert resp.status_code == 201
    assert resp.json()["user"]["phone"] == "+91 98400 11223"


async def test_login_success_and_me(client, register):
    payload, _ = await register("patient")
    resp = await client.post(
        "/api/auth/login", json={"email": payload["email"].upper(), "password": PASSWORD}
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    me = await client.get("/api/auth/me", headers=bearer(token))
    assert me.status_code == 200
    assert me.json()["email"] == payload["email"]
    assert me.json()["account_type"] == "patient"

    user = await User.find_one(User.email == payload["email"])
    assert user.last_login_at is not None


async def test_login_wrong_password_and_unknown_email_same_response(client, register):
    payload, _ = await register("caretaker")
    wrong = await client.post("/api/auth/login", json={"email": payload["email"], "password": "Wrong1234"})
    unknown = await client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "Wrong1234"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["error"]["code"] == "invalid_credentials"


async def test_login_throttled_after_repeated_failures(client, register, settings):
    payload, _ = await register("caretaker")
    for _ in range(settings.login_max_failures):
        r = await client.post("/api/auth/login", json={"email": payload["email"], "password": "Wrong1234"})
        assert r.status_code == 401
    r = await client.post("/api/auth/login", json={"email": payload["email"], "password": PASSWORD})
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0


async def test_disabled_user_cannot_login_or_use_token(client, register):
    payload, reg = await register("guardian")
    user = await User.find_one(User.email == payload["email"])
    user.is_active = False
    await user.save()
    r = await client.post("/api/auth/login", json={"email": payload["email"], "password": PASSWORD})
    assert r.status_code == 403
    r = await client.get("/api/auth/me", headers=bearer(reg["access_token"]))
    assert r.status_code == 401


async def test_me_requires_valid_token(client):
    assert (await client.get("/api/auth/me")).status_code == 401
    r = await client.get("/api/auth/me", headers=bearer("garbage.token.value"))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "not_authenticated"
    assert r.headers.get("www-authenticate") == "Bearer"


async def test_tampered_token_rejected(client, register):
    _, reg = await register("caretaker")
    header, payload, sig = reg["access_token"].split(".")
    tampered = f"{header}.{payload}.{sig[:-2]}{'AA' if sig[-2:] != 'AA' else 'BB'}"
    assert (await client.get("/api/auth/me", headers=bearer(tampered))).status_code == 401


async def test_refresh_rotates_token_and_detects_reuse(client, register, settings):
    await register("caretaker")
    old_cookie = client.cookies.get(settings.refresh_cookie_name)
    assert old_cookie

    r = await client.post("/api/auth/refresh")
    assert r.status_code == 200
    assert r.json()["access_token"]
    new_cookie = client.cookies.get(settings.refresh_cookie_name)
    assert new_cookie and new_cookie != old_cookie

    # Only hashes are stored
    assert await AuthSession.find_one({"token_hash": new_cookie}) is None

    # Replaying the old (rotated) token fails and revokes every session
    client.cookies.clear()
    client.cookies.set(settings.refresh_cookie_name, old_cookie, path="/api/auth")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401
    client.cookies.clear()
    client.cookies.set(settings.refresh_cookie_name, new_cookie, path="/api/auth")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401


async def test_refresh_without_cookie_fails(client):
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_refresh"


async def test_logout_revokes_refresh_token(client, register, settings):
    await register("guardian")
    cookie = client.cookies.get(settings.refresh_cookie_name)
    r = await client.post("/api/auth/logout")
    assert r.status_code == 200
    client.cookies.set(settings.refresh_cookie_name, cookie, path="/api/auth")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401


async def test_health(client):
    r = await client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "up"}


async def test_unknown_route_uses_error_format(client):
    r = await client.get("/api/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
