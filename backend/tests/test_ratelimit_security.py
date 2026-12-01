import pytest

from app.core.errors import AppError
from app.security.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.security.passwords import hash_password, verify_password
from app.security.ratelimit import check_rate
from tests.conftest import register_user


async def test_rate_limiter_blocks_after_limit():
    for _ in range(3):
        await check_rate("t:unit", 3, 60)
    with pytest.raises(AppError) as e:
        await check_rate("t:unit", 3, 60)
    assert e.value.status_code == 429


def test_secrets_round_trip_and_masking():
    tok = encrypt_secret("sk-supersecret1234")
    assert "supersecret" not in tok and decrypt_secret(tok) == "sk-supersecret1234"
    assert decrypt_secret("garbage") is None
    assert mask_secret("sk-supersecret1234") == "••••1234" and mask_secret(None) is None


def test_password_hash_is_salted_argon2():
    h1, h2 = hash_password("Correct-Horse-9"), hash_password("Correct-Horse-9")
    assert h1 != h2 and h1.startswith("$argon2") and verify_password("Correct-Horse-9", h1) and not verify_password("nope", h1)


async def test_security_headers_and_no_admin_self_signup(client):
    r = await client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    t = await register_user(client)
    assert t["user"]["role"] == "user"
    r = await client.post("/api/v1/auth/register", json={"email": "evil@example.com", "password": "Str0ngPassw0rd", "role": "admin"})
    assert r.json()["user"]["role"] == "user"  # role field ignored: no privilege escalation at signup


async def test_expired_and_tampered_tokens_rejected(client):
    from datetime import UTC, datetime, timedelta

    import jwt

    from app.core.config import get_settings
    t = await register_user(client)
    s = get_settings()
    expired = jwt.encode({"sub": t["user"]["id"], "role": "user", "type": "access", "exp": datetime.now(UTC) - timedelta(minutes=1)}, s.secret_key, algorithm="HS256")
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"})).status_code == 401
    forged = jwt.encode({"sub": t["user"]["id"], "role": "admin", "type": "access", "exp": datetime.now(UTC) + timedelta(minutes=5)}, "wrong-key-wrong-key-wrong-key-123456", algorithm="HS256")
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"})).status_code == 401
    refresh_as_access = t["refresh_token"]
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh_as_access}"})).status_code == 401


async def test_admin_endpoint_rbac(client, engine):
    from sqlalchemy import update

    from app.database.session import session_factory
    from app.models import User
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    assert (await client.get("/api/v1/admin/overview", headers=h)).status_code == 403
    assert (await client.get("/api/v1/admin/overview")).status_code == 401
    async with session_factory()() as db:
        await db.execute(update(User).where(User.id == t["user"]["id"]).values(role="admin"))
        await db.commit()
    # Role is read from the DB per request, so a stale 'user' token cannot keep or gain privileges incorrectly.
    r = await client.get("/api/v1/admin/overview", headers=h)
    assert r.status_code == 200 and r.json()["users"] == 1
