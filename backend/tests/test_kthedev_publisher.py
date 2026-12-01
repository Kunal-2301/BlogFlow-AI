"""kthedev.com adapter: drafts only, never overwrites a non-draft or a hand-made post, never accepts a secret key.
Supabase (GoTrue, PostgREST, Storage) is mocked with respx; no network."""
import base64
import json

import httpx
import pytest
import respx

from app.core.errors import AppError
from app.publishing import kthedev as kt
from app.publishing.base import PostPayload, PublishError
from app.publishing.kthedev import KthedevPublisher, check_publishable_key, normalize_slug
from tests.conftest import register_user

SB = "https://abcd.supabase.co"
KEY = "sb_publishable_test123"


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch):
    async def ok(url, resolver=None):
        return url
    monkeypatch.setattr(kt, "validate_url", ok)


def payload(**kw) -> PostPayload:
    base = dict(title="Agents, Measured", html="<p>x</p>", markdown="Body text [1].\n\n## References\n\n1. [A](https://a.example)\n",
                slug="Agents: Measured!", excerpt="Short summary.", category=None,
                tags=["AI", "ai", "agents"] + [f"t{i}" for i in range(12)], seo_title="Agents measured", meta_description="Meta.",
                cover_image=b"\x89PNG fake", cover_mime="image/png", cover_alt="A chart")
    base.update(kw)
    return PostPayload(**base)


def mock_supabase(router, *, existing=None, insert_status=201, patch_rows=None):
    calls = {"uploads": [], "deletes": [], "inserts": [], "patches": []}
    router.post(f"{SB}/auth/v1/token").mock(return_value=httpx.Response(200, json={"access_token": "jwt-admin"}))
    router.post(f"{SB}/auth/v1/logout").mock(return_value=httpx.Response(204))
    router.get(f"{SB}/rest/v1/blog_posts").mock(return_value=httpx.Response(200, json=[existing] if existing else []))

    def upload(req):
        calls["uploads"].append(req.url.path)
        return httpx.Response(200, json={"Key": "media/x"})
    router.post(url__startswith=f"{SB}/storage/v1/object/media/").mock(side_effect=upload)

    def delete(req):
        calls["deletes"].append(req.url.path)
        return httpx.Response(200, json={})
    router.delete(url__startswith=f"{SB}/storage/v1/object/media/").mock(side_effect=delete)

    def insert(req):
        assert req.headers["authorization"] == "Bearer jwt-admin" and req.headers["apikey"] == KEY
        row = json.loads(req.content)
        calls["inserts"].append(row)
        if insert_status >= 400:
            return httpx.Response(insert_status, json={"code": "23505", "message": "duplicate key value violates unique constraint"})
        return httpx.Response(201, json=[{"id": "post-1", **row}])
    router.post(f"{SB}/rest/v1/blog_posts").mock(side_effect=insert)

    def patch(req):
        calls["patches"].append((dict(req.url.params), json.loads(req.content)))
        return httpx.Response(200, json=patch_rows if patch_rows is not None else [{"id": existing["id"]}])
    router.patch(f"{SB}/rest/v1/blog_posts").mock(side_effect=patch)
    return calls


def pub():
    return KthedevPublisher(SB, "blogflow@kthedev.com", "pw", KEY, "https://www.kthedev.com")


async def test_new_post_is_inserted_as_a_draft_with_site_limits():
    with respx.mock(assert_all_called=False) as router:
        calls = mock_supabase(router)
        res = await pub().publish(payload(), as_draft=True, existing_external_id=None)
    assert res.state == "draft" and res.external_id == "post-1" and res.url == "https://www.kthedev.com/admin/#/blog"
    row = calls["inserts"][0]
    assert row["status"] == "draft" and row["slug"] == "agents-measured"
    assert row["body_md"].startswith("Body text [1].") and "## References" in row["body_md"]
    assert len(row["tags"]) == 10 and row["tags"][:2] == ["AI", "agents"]  # deduped case-insensitively, capped at 10
    assert row["cover_image_path"].startswith("blog/blogflow-") and row["cover_image_path"].endswith(".png")
    assert row["cover_alt"] == "A chart" and calls["uploads"]


async def test_refuses_to_publish_live():
    with respx.mock(assert_all_called=False) as router:
        calls = mock_supabase(router)
        with pytest.raises(PublishError, match="drafts only"):
            await pub().publish(payload(), as_draft=False, existing_external_id=None)
    assert not calls["inserts"] and not router.calls  # refused before any network call


@pytest.mark.parametrize("status", ["published", "scheduled", "archived"])
async def test_never_overwrites_a_post_that_is_no_longer_a_draft(status):
    with respx.mock(assert_all_called=False) as router:
        calls = mock_supabase(router, existing={"id": "post-1", "status": status, "cover_image_path": None})
        with pytest.raises(PublishError, match=status):
            await pub().publish(payload(), as_draft=True, existing_external_id="post-1")
    assert not calls["patches"] and not calls["uploads"] and not calls["inserts"]


async def test_updates_existing_draft_atomically_and_replaces_only_its_own_cover():
    with respx.mock(assert_all_called=False) as router:
        calls = mock_supabase(router, existing={"id": "post-1", "status": "draft", "cover_image_path": "blog/blogflow-old.png"})
        await pub().publish(payload(), as_draft=True, existing_external_id="post-1")
    params, row = calls["patches"][0]
    assert params == {"id": "eq.post-1", "status": "eq.draft"}  # the status filter makes the "still a draft" check atomic
    assert calls["deletes"] == ["/storage/v1/object/media/blog/blogflow-old.png"]

    with respx.mock(assert_all_called=False) as router:  # a cover uploaded by hand in the site admin is never deleted
        calls = mock_supabase(router, existing={"id": "post-1", "status": "draft", "cover_image_path": "blog/hand-made.webp"})
        await pub().publish(payload(), as_draft=True, existing_external_id="post-1")
    assert calls["deletes"] == []


async def test_draft_published_meanwhile_changes_nothing():
    with respx.mock(assert_all_called=False) as router:
        calls = mock_supabase(router, existing={"id": "post-1", "status": "draft", "cover_image_path": None}, patch_rows=[])
        with pytest.raises(PublishError, match="stopped being a draft"):
            await pub().publish(payload(), as_draft=True, existing_external_id="post-1")
    assert len(calls["deletes"]) == 1 and calls["deletes"][0].split("/media/")[1].startswith("blog/blogflow-")  # new upload cleaned up


async def test_taken_slug_fails_clearly_and_cleans_up_the_upload():
    with respx.mock(assert_all_called=False) as router:
        calls = mock_supabase(router, insert_status=409)
        with pytest.raises(PublishError, match="already exists"):
            await pub().publish(payload(), as_draft=True, existing_external_id=None)
    assert len(calls["uploads"]) == 1 and len(calls["deletes"]) == 1


async def test_deleted_on_site_is_recreated():
    with respx.mock(assert_all_called=False) as router:
        calls = mock_supabase(router, existing=None)
        res = await pub().publish(payload(cover_image=None), as_draft=True, existing_external_id="gone")
    assert res.external_id == "post-1" and calls["inserts"] and "cover_image_path" not in calls["inserts"][0]


async def test_bad_login_and_non_admin_are_explained():
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{SB}/auth/v1/token").mock(return_value=httpx.Response(400, json={"error": "invalid_grant"}))
        with pytest.raises(PublishError, match="rejected the login"):
            await pub().publish(payload(), as_draft=True, existing_external_id=None)
    with respx.mock(assert_all_called=False) as router:
        mock_supabase(router)
        router.post(f"{SB}/rest/v1/blog_posts").mock(return_value=httpx.Response(403, json={"code": "42501", "message": "rls"}))
        with pytest.raises(PublishError, match="admin_users"):
            await pub().publish(payload(cover_image=None), as_draft=True, existing_external_id=None)


async def test_cover_outside_media_bucket_rules_is_skipped():
    with respx.mock(assert_all_called=False) as router:
        calls = mock_supabase(router)
        await pub().publish(payload(cover_mime="image/svg+xml"), as_draft=True, existing_external_id=None)
        await pub().publish(payload(cover_image=b"x" * (5 * 1024 * 1024 + 1)), as_draft=True, existing_external_id=None)
    assert not calls["uploads"] and all("cover_image_path" not in r for r in calls["inserts"])


def _jwt(role):
    part = base64.urlsafe_b64encode(json.dumps({"role": role}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJIUzI1NiJ9.{part}.sig"


def test_only_publishable_keys_are_accepted():
    check_publishable_key("sb_publishable_abc")
    check_publishable_key(_jwt("anon"))
    for bad in ("sb_secret_abc", _jwt("service_role"), "nonsense"):
        with pytest.raises(ValueError):
            check_publishable_key(bad)


def test_slug_normalisation_matches_site_domain():
    assert normalize_slug("  Hello, World -- 2026 ") == "hello-world-2026"
    assert normalize_slug("!!!") == "post"
    assert len(normalize_slug("a" * 300)) == 120


async def test_account_api_stores_config_encrypted_and_rejects_secret_keys(client, monkeypatch):
    import app.security.ssrf as ssrf
    from app.database.session import session_factory
    from app.models import PublishingAccount
    from app.services.publishing import _drafts_only, get_adapter

    async def ok(url, resolver=None):
        return url
    monkeypatch.setattr(ssrf, "validate_url", ok)
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    body = {"platform": "kthedev", "label": "kthedev.com", "base_url": SB, "username": "blogflow@kthedev.com",
            "app_password": "secret-pw", "site_url": "https://www.kthedev.com"}
    r = await client.post("/api/v1/publishing/accounts", headers=h, json={**body, "publishable_key": "sb_secret_nope"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_key"
    r = await client.post("/api/v1/publishing/accounts", headers=h, json={**body, "publishable_key": KEY})
    assert r.status_code == 201 and r.json()["platform"] == "kthedev"
    async with session_factory()() as db:
        acc = await db.get(PublishingAccount, r.json()["id"])
        assert "secret-pw" not in acc.encrypted_secret and KEY not in acc.encrypted_secret
        adapter, _, platform = await get_adapter(db, acc.user_id, acc.id)
    assert platform == "kthedev" and isinstance(adapter, KthedevPublisher)
    assert adapter._password == "secret-pw" and adapter._key == KEY and adapter.site == "https://www.kthedev.com"
    with pytest.raises(AppError) as e:
        _drafts_only("kthedev")
    assert e.value.code == "drafts_only"
    _drafts_only("wordpress")
