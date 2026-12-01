"""Ghost, DEV (Forem) and Hashnode adapters. All HTTP is mocked with respx; no network."""
import json

import httpx
import jwt
import pytest
import respx

from app.publishing import devto as dv
from app.publishing import ghost as gh
from app.publishing.base import PostPayload, PublishError
from app.publishing.devto import DevtoPublisher, forem_tags
from app.publishing.ghost import GhostPublisher, check_admin_key
from app.publishing.hashnode import GQL, HashnodePublisher, publication_host
from tests.conftest import register_user

GHOST = "https://blog.example"
GKEY = "a" * 24 + ":" + "0f" * 32


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch):
    async def ok(url, resolver=None):
        return url
    monkeypatch.setattr(gh, "validate_url", ok)
    monkeypatch.setattr(dv, "validate_url", ok)


def payload(**kw) -> PostPayload:
    base = dict(title="Agents, Measured", html="<p>Body</p>", markdown="Body [1].", slug="agents-measured", excerpt="Short.",
                category="AI", tags=["machine-learning", "AI", "Python 3", "llms", "evals"], seo_title="Agents",
                meta_description="Meta.", cover_image=b"\x89PNG", cover_mime="image/png", cover_alt="A chart")
    base.update(kw)
    return PostPayload(**base)


# ───────── Ghost ─────────
def test_ghost_key_format():
    check_admin_key(GKEY)
    for bad in ("nope", "a" * 24, "sb_secret_x"):
        with pytest.raises(ValueError):
            check_admin_key(bad)


async def test_ghost_create_with_cover_and_valid_jwt():
    seen = {}
    with respx.mock() as router:
        router.post(f"{GHOST}/ghost/api/admin/images/upload/").mock(
            return_value=httpx.Response(201, json={"images": [{"url": f"{GHOST}/content/images/c.png"}]}))

        def create(req):
            seen["auth"], seen["body"], seen["q"] = req.headers["authorization"], json.loads(req.content), req.url.params
            return httpx.Response(201, json={"posts": [{"id": "g1", "url": f"{GHOST}/agents-measured/", "status": "published"}]})
        router.post(f"{GHOST}/ghost/api/admin/posts/").mock(side_effect=create)
        res = await GhostPublisher(GHOST, GKEY).publish(payload(), as_draft=False, existing_external_id=None)
    assert (res.external_id, res.state) == ("g1", "published")
    token = seen["auth"].removeprefix("Ghost ")
    assert jwt.get_unverified_header(token)["kid"] == "a" * 24
    jwt.decode(token, bytes.fromhex("0f" * 32), algorithms=["HS256"], audience="/admin/")
    p = seen["body"]["posts"][0]
    assert seen["q"]["source"] == "html" and p["feature_image"].endswith("c.png") and p["status"] == "published"
    assert p["tags"][0] == {"name": "AI"}


async def test_ghost_update_sends_updated_at_and_unpublish_moves_to_draft():
    with respx.mock() as router:
        router.get(f"{GHOST}/ghost/api/admin/posts/g1/").mock(
            return_value=httpx.Response(200, json={"posts": [{"id": "g1", "updated_at": "2026-01-01T00:00:00.000Z"}]}))
        put = router.put(f"{GHOST}/ghost/api/admin/posts/g1/").mock(
            return_value=httpx.Response(200, json={"posts": [{"id": "g1", "url": "u", "status": "draft"}]}))
        p = GhostPublisher(GHOST, GKEY)
        res = await p.publish(payload(cover_image=None), as_draft=True, existing_external_id="g1")
        await p.unpublish("g1")
    assert res.state == "draft"
    bodies = [json.loads(c.request.content)["posts"][0] for c in put.calls]
    assert all(b["updated_at"] == "2026-01-01T00:00:00.000Z" for b in bodies) and bodies[1] == {"status": "draft", "updated_at": bodies[1]["updated_at"]}


async def test_ghost_deleted_post_is_recreated_and_bad_key_is_clear():
    with respx.mock() as router:
        router.get(f"{GHOST}/ghost/api/admin/posts/gone/").mock(return_value=httpx.Response(404, json={"errors": [{"message": "NotFound"}]}))
        router.post(f"{GHOST}/ghost/api/admin/posts/").mock(return_value=httpx.Response(201, json={"posts": [{"id": "g2", "status": "published"}]}))
        res = await GhostPublisher(GHOST, GKEY).publish(payload(cover_image=None), as_draft=False, existing_external_id="gone")
    assert res.external_id == "g2"
    with respx.mock() as router:
        router.get(f"{GHOST}/ghost/api/admin/posts/").mock(return_value=httpx.Response(401, json={"errors": [{"message": "x"}]}))
        with pytest.raises(PublishError, match="Admin API key"):
            await GhostPublisher(GHOST, GKEY).test()


# ───────── DEV ─────────
def test_forem_tags_are_four_alphanumeric():
    assert forem_tags(["machine-learning", "AI", "Python 3", "llms", "evals"], "AI") == ["ai", "machinelearning", "python3", "llms"]


async def test_devto_create_update_unpublish():
    with respx.mock() as router:
        def create(req):
            assert req.headers["api-key"] == "devkey123"
            a = json.loads(req.content)["article"]
            assert a["published"] is True and a["body_markdown"] == "Body [1]." and len(a["tags"]) == 4
            return httpx.Response(201, json={"id": 77, "url": "https://dev.to/k/agents-measured-1abc"})
        router.post("https://dev.to/api/articles").mock(side_effect=create)
        put = router.put("https://dev.to/api/articles/77").mock(return_value=httpx.Response(200, json={"id": 77, "url": "u"}))
        p = DevtoPublisher("devkey123")
        res = await p.publish(payload(), as_draft=False, existing_external_id=None)
        await p.publish(payload(), as_draft=False, existing_external_id="77")
        await p.unpublish("77")
    assert res.external_id == "77" and res.url.startswith("https://dev.to/")
    assert json.loads(put.calls[1].request.content) == {"article": {"published": False}}


async def test_devto_rate_limit_is_retryable():
    with respx.mock() as router:
        router.post("https://dev.to/api/articles").mock(return_value=httpx.Response(429))
        with pytest.raises(PublishError) as e:
            await DevtoPublisher("devkey123").publish(payload(), as_draft=False, existing_external_id=None)
    assert e.value.retryable


# ───────── Hashnode ─────────
def gql_router(router, handlers: dict):
    calls = []

    def handle(req):
        assert req.headers["authorization"] == "hn-token-123"
        body = json.loads(req.content)
        name = next(k for k in handlers if k in body["query"])
        calls.append((name, body["variables"]))
        return httpx.Response(200, json=handlers[name](body["variables"]))
    router.post(GQL).mock(side_effect=handle)
    return calls


def test_publication_host():
    assert publication_host("https://Kunal.hashnode.dev/") == "kunal.hashnode.dev"
    assert publication_host("blog.example.com") == "blog.example.com"
    with pytest.raises(ValueError):
        publication_host("nope")


async def test_hashnode_publish_then_update_then_remove():
    with respx.mock() as router:
        calls = gql_router(router, {
            "publication(": lambda v: {"data": {"publication": {"id": "pub1", "url": "https://k.hashnode.dev"}}},
            "publishPost": lambda v: {"data": {"publishPost": {"post": {"id": "p1", "slug": "s", "url": "https://k.hashnode.dev/s"}}}},
            "updatePost": lambda v: {"data": {"updatePost": {"post": {"id": "p1", "slug": "s", "url": "https://k.hashnode.dev/s"}}}},
            "removePost": lambda v: {"data": {"removePost": {"post": {"id": "p1"}}}},
        })
        p = HashnodePublisher("hn-token-123", "https://k.hashnode.dev")
        res = await p.publish(payload(), as_draft=False, existing_external_id=None)
        res2 = await p.publish(payload(), as_draft=False, existing_external_id=res.external_id)
        await p.unpublish(res2.external_id)
    assert res.external_id == res2.external_id == "post:p1"
    assert [c[0] for c in calls] == ["publication(", "publishPost", "updatePost", "removePost"]
    inp = calls[1][1]["input"]
    assert inp["publicationId"] == "pub1" and inp["contentMarkdown"] == "Body [1]." and len(inp["tags"]) == 5
    assert calls[2][1]["input"]["id"] == "p1" and HashnodePublisher.unpublish_deletes


async def test_hashnode_drafts_and_guards():
    with respx.mock() as router:
        gql_router(router, {
            "publication(": lambda v: {"data": {"publication": {"id": "pub1", "url": "u"}}},
            "createDraft": lambda v: {"data": {"createDraft": {"draft": {"id": "d1", "slug": "s"}}}},
        })
        p = HashnodePublisher("hn-token-123", "k.hashnode.dev")
        res = await p.publish(payload(), as_draft=True, existing_external_id=None)
    assert (res.external_id, res.state) == ("draft:d1", "draft")
    for existing in ("draft:d1", "post:p1"):
        with pytest.raises(PublishError):
            await p.publish(payload(), as_draft=True, existing_external_id=existing)


async def test_hashnode_auth_error_and_deleted_post_republishes():
    with respx.mock() as router:
        gql_router(router, {"me": lambda v: {"errors": [{"message": "bad", "extensions": {"code": "UNAUTHENTICATED"}}]}})
        with pytest.raises(PublishError, match="access token"):
            await HashnodePublisher("hn-token-123", "k.hashnode.dev").test()
    with respx.mock() as router:
        calls = gql_router(router, {
            "updatePost": lambda v: {"errors": [{"message": "Post not found", "extensions": {"code": "NOT_FOUND"}}]},
            "publication(": lambda v: {"data": {"publication": {"id": "pub1", "url": "u"}}},
            "publishPost": lambda v: {"data": {"publishPost": {"post": {"id": "p2", "slug": "s", "url": "u2"}}}},
        })
        res = await HashnodePublisher("hn-token-123", "k.hashnode.dev").publish(payload(), as_draft=False, existing_external_id="post:p1")
    assert res.external_id == "post:p2" and [c[0] for c in calls] == ["updatePost", "publication(", "publishPost"]


# ───────── account API + detection ─────────
async def test_account_api_validates_each_platform(client, monkeypatch):
    import app.security.ssrf as ssrf
    from app.database.session import session_factory
    from app.models import PublishingAccount
    from app.services.publishing import get_adapter

    async def ok(url, resolver=None):
        return url
    monkeypatch.setattr(ssrf, "validate_url", ok)
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    acc = lambda **kw: client.post("/api/v1/publishing/accounts", headers=h, json={"label": "x", **kw})  # noqa: E731
    assert (await acc(platform="ghost", base_url=GHOST, app_password="wrong")).json()["error"]["code"] == "invalid_key"
    assert (await acc(platform="devto", base_url="https://dev.to", app_password="")).json()["error"]["code"] == "invalid_key"
    assert (await acc(platform="hashnode", base_url="https://nodot", app_password="hn-token-123")).json()["error"]["code"] == "invalid_url"
    ids = {}
    for plat, url, key in (("ghost", GHOST, GKEY), ("devto", "https://dev.to", "devkey123"), ("hashnode", "https://k.hashnode.dev", "hn-token-123")):
        r = await acc(platform=plat, base_url=url, app_password=key)
        assert r.status_code == 201 and "signing_secret" not in r.json()
        ids[plat] = r.json()["id"]
    async with session_factory()() as db:
        for plat, cls in (("ghost", GhostPublisher), ("devto", DevtoPublisher), ("hashnode", HashnodePublisher)):
            a = await db.get(PublishingAccount, ids[plat])
            adapter, _, platform = await get_adapter(db, a.user_id, a.id)
            assert platform == plat and isinstance(adapter, cls)


async def test_detect_ghost_hashnode_devto(client, monkeypatch):
    import app.security.ssrf as ssrf

    async def ok(url, resolver=None):
        return url
    monkeypatch.setattr(ssrf, "validate_url", ok)
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    html = {"content-type": "text/html"}
    with respx.mock() as router:
        router.get("https://ghost.example").mock(return_value=httpx.Response(200, headers=html, text='<meta name="generator" content="Ghost 5.80">'))
        router.get("https://k.hashnode.dev").mock(return_value=httpx.Response(200, headers=html, text="<html></html>"))
        det = lambda u: client.post("/api/v1/publishing/detect", headers=h, json={"url": u})  # noqa: E731
        assert (await det("ghost.example")).json()["platform"] == "ghost"
        assert (await det("https://k.hashnode.dev")).json()["platform"] == "hashnode"
        assert (await det("https://dev.to/kunal")).json()["platform"] == "devto"
