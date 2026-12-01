from tests.conftest import register_user


async def test_register_login_me(client):
    t = await register_user(client)
    r = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {t['access_token']}"})
    assert r.status_code == 200 and r.json()["email"] == "a@example.com"
    assert "password" not in r.text
    r = await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "Str0ngPassw0rd"})
    assert r.status_code == 200


async def test_duplicate_and_weak_password(client):
    await register_user(client)
    r = await client.post("/api/v1/auth/register", json={"email": "a@example.com", "password": "Str0ngPassw0rd"})
    assert r.status_code == 409
    r = await client.post("/api/v1/auth/register", json={"email": "b@example.com", "password": "short"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "weak_password"


async def test_bad_login_and_unauthenticated(client):
    await register_user(client)
    r = await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "wrong-Password1"})
    assert r.status_code == 401
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": "Bearer junk"})).status_code == 401


async def test_refresh_rotation_and_reuse_detection(client):
    t = await register_user(client)
    old = t["refresh_token"]
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": old})
    assert r.status_code == 200
    new = r.json()["refresh_token"]
    assert new != old
    # reusing the rotated token revokes the entire family, including the new token
    assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": old})).status_code == 401
    assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": new})).status_code == 401


async def test_logout_revokes(client):
    t = await register_user(client)
    assert (await client.post("/api/v1/auth/logout", json={"refresh_token": t["refresh_token"]})).status_code == 204
    assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": t["refresh_token"]})).status_code == 401


async def test_refresh_token_cookie_is_httponly_and_csrf_protected(client):
    r = await client.post("/api/v1/auth/register", json={"email": "c@example.com", "password": "Str0ngPassw0rd"})
    sc = r.headers["set-cookie"].lower()
    assert "blogflow_rt=" in sc and "httponly" in sc and "samesite=strict" in sc and "path=/api/v1/auth" in sc
    # Cookie-only refresh (what the browser does) needs the custom CSRF header...
    r = await client.post("/api/v1/auth/refresh", json={})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf"
    r = await client.post("/api/v1/auth/refresh", json={}, headers={"X-BlogFlow-CSRF": "1"})
    assert r.status_code == 200 and r.json()["access_token"]
    # ...and rotation updated the cookie, so the next cookie refresh works too.
    assert (await client.post("/api/v1/auth/refresh", json={}, headers={"X-BlogFlow-CSRF": "1"})).status_code == 200


async def test_logout_clears_cookie_and_revokes(client):
    await client.post("/api/v1/auth/register", json={"email": "d@example.com", "password": "Str0ngPassw0rd"})
    r = await client.post("/api/v1/auth/logout", json={})
    assert r.status_code == 204 and "blogflow_rt=" in r.headers["set-cookie"].lower() and "max-age=0" in r.headers["set-cookie"].lower()
    assert (await client.post("/api/v1/auth/refresh", json={}, headers={"X-BlogFlow-CSRF": "1"})).status_code == 401
