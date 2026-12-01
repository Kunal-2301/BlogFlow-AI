"""Generic "your website" webhook adapter: signed JSON, error classification, no redirects, account API + detection.
All HTTP is mocked with respx; no network."""
import base64
import hashlib
import hmac
import json

import httpx
import pytest
import respx

from app.publishing import webhook as wh
from app.publishing.base import PostPayload, PublishError
from app.publishing.webhook import WebhookPublisher, sign
from tests.conftest import register_user

EP = "https://myblog.example/api/blogflow"
SECRET = "bfwh_test_secret_value_123456"


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch):
    async def ok(url, resolver=None):
        return url
    monkeypatch.setattr(wh, "validate_url", ok)


def payload(**kw) -> PostPayload:
    base = dict(title="Agents, Measured", html="<p>x</p>", markdown="Body [1].", slug="agents-measured", excerpt="Short.",
                category="AI", tags=["ai"], seo_title="Agents", meta_description="Meta.", cover_image=b"\x89PNG", cover_alt="A chart")
    base.update(kw)
    return PostPayload(**base)


async def test_publish_sends_signed_json_and_reads_id_and_url():
    seen = {}
    with respx.mock() as router:
        def handler(req):
            seen["body"], seen["h"] = req.content, req.headers
            return httpx.Response(200, json={"id": 42, "url": "https://myblog.example/blog/agents-measured"})
        router.post(EP).mock(side_effect=handler)
        res = await WebhookPublisher(EP, SECRET).publish(payload(), as_draft=False, existing_external_id=None)
    assert res.external_id == "42" and res.url.endswith("/agents-measured") and res.state == "published"
    h = seen["h"]
    assert h["x-blogflow-event"] == "post.publish"
    expected = "sha256=" + hmac.new(SECRET.encode(), h["x-blogflow-timestamp"].encode() + b"." + seen["body"], hashlib.sha256).hexdigest()
    assert h["x-blogflow-signature"] == expected == sign(SECRET, h["x-blogflow-timestamp"], seen["body"])
    d = json.loads(seen["body"])
    assert d["post"]["title"] == "Agents, Measured" and d["post"]["html"] == "<p>x</p>"
    assert base64.b64decode(d["post"]["cover_image"]["base64"]) == b"\x89PNG"


async def test_draft_update_keeps_existing_id_when_site_returns_nothing():
    with respx.mock() as router:
        route = router.post(EP).mock(return_value=httpx.Response(204))
        res = await WebhookPublisher(EP, SECRET).publish(payload(), as_draft=True, existing_external_id="abc")
    assert res.external_id == "abc" and res.url is None and res.state == "draft"
    assert json.loads(route.calls[0].request.content)["external_id"] == "abc"


async def test_non_http_url_in_response_is_ignored():
    with respx.mock() as router:
        router.post(EP).mock(return_value=httpx.Response(200, json={"id": "1", "url": "javascript:alert(1)"}))
        res = await WebhookPublisher(EP, SECRET).publish(payload(), as_draft=False, existing_external_id=None)
    assert res.url is None


@pytest.mark.parametrize(("status", "retryable"), [(500, True), (429, True), (401, False), (400, False), (302, False)])
async def test_errors_are_classified(status, retryable):
    with respx.mock() as router:
        router.post(EP).mock(return_value=httpx.Response(status, headers={"location": "http://10.0.0.1/"}))
        with pytest.raises(PublishError) as e:
            await WebhookPublisher(EP, SECRET).publish(payload(), as_draft=False, existing_external_id=None)
    assert e.value.retryable is retryable


async def test_unpublish_and_ping_events():
    with respx.mock() as router:
        route = router.post(EP).mock(return_value=httpx.Response(200, json={}))
        p = WebhookPublisher(EP, SECRET)
        await p.unpublish("42")
        await p.test()
    events = [c.request.headers["x-blogflow-event"] for c in route.calls]
    assert events == ["post.unpublish", "ping"]


async def test_account_api_generates_secret_once_and_wires_adapter(client, monkeypatch):
    import app.security.ssrf as ssrf
    from app.database.session import session_factory
    from app.models import PublishingAccount
    from app.services.publishing import get_adapter

    async def ok(url, resolver=None):
        return url
    monkeypatch.setattr(ssrf, "validate_url", ok)
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    r = await client.post("/api/v1/publishing/accounts", headers=h,
                          json={"platform": "webhook", "label": "My blog", "base_url": "http://myblog.example/api/blogflow"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsafe_url"
    r = await client.post("/api/v1/publishing/accounts", headers=h, json={"platform": "webhook", "label": "My blog", "base_url": EP})
    assert r.status_code == 201
    secret = r.json()["signing_secret"]
    assert secret.startswith("bfwh_")
    listed = (await client.get("/api/v1/publishing/accounts", headers=h)).json()["items"]
    assert all("signing_secret" not in a for a in listed)
    async with session_factory()() as db:
        acc = await db.get(PublishingAccount, r.json()["id"])
        assert secret not in acc.encrypted_secret
        adapter, _, platform = await get_adapter(db, acc.user_id, acc.id)
    assert platform == "webhook" and isinstance(adapter, WebhookPublisher) and adapter._secret == secret
    # WordPress still needs its credentials
    r = await client.post("/api/v1/publishing/accounts", headers=h, json={"platform": "wordpress", "label": "WP", "base_url": EP})
    assert r.status_code == 422 and r.json()["error"]["code"] == "account_incomplete"


async def test_detect_wordpress_vs_custom_site(client, monkeypatch):
    import app.security.ssrf as ssrf

    async def ok(url, resolver=None):
        return url
    monkeypatch.setattr(ssrf, "validate_url", ok)
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    with respx.mock() as router:
        router.get("https://wp.example").mock(return_value=httpx.Response(
            200, headers={"content-type": "text/html", "link": '<https://wp.example/wp-json/>; rel="https://api.w.org/"'}, text="<html></html>"))
        router.get("https://custom.example").mock(return_value=httpx.Response(200, headers={"content-type": "text/html"}, text="<html>hi</html>"))
        a = (await client.post("/api/v1/publishing/detect", headers=h, json={"url": "wp.example"})).json()
        b = (await client.post("/api/v1/publishing/detect", headers=h, json={"url": "https://custom.example/"})).json()
    assert a["platform"] == "wordpress" and a["site_url"] == "https://wp.example"
    assert b["platform"] == "webhook" and b["suggested_endpoint"] == "https://custom.example/api/blogflow"
