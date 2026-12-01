import httpx
import respx

from tests.conftest import register_user


@respx.mock
async def test_settings_rejects_unavailable_model_and_bad_key(client):
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    respx.get("https://api.openai.com/v1/models/gpt-6-luna").mock(return_value=httpx.Response(404, json={"error": {"code": "model_not_found", "message": "nope"}}))
    respx.get("https://api.openai.com/v1/models/gpt-4o-mini").mock(side_effect=lambda req: httpx.Response(
        200 if req.headers["authorization"] == "Bearer sk-good" else 401, json={"id": "gpt-4o-mini"} if req.headers["authorization"] == "Bearer sk-good" else {"error": {"code": "expired_secret_key", "message": "expired"}}))
    r = await client.put("/api/v1/settings", headers=h, json={"providers": [{"kind": "llm", "name": "openai", "model": "gpt-6-luna", "api_key": "sk-good"}]})
    assert r.status_code == 422 and "gpt-6-luna" in r.json()["error"]["message"]
    r = await client.put("/api/v1/settings", headers=h, json={"providers": [{"kind": "llm", "name": "openai", "model": "gpt-4o-mini", "api_key": "sk-expired"}]})
    assert r.status_code == 422 and "expired_secret_key" in r.json()["error"]["message"]
    r = await client.put("/api/v1/settings", headers=h, json={"providers": [{"kind": "llm", "name": "openai", "model": "gpt-4o-mini", "api_key": "sk-good"}]})
    assert r.status_code == 200 and r.json()["providers"][0]["model"] == "gpt-4o-mini"
    # nothing was saved by the rejected attempts
    assert len(r.json()["providers"]) == 1


@respx.mock
async def test_settings_save_is_not_blocked_when_provider_unreachable(client):
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    respx.get("https://api.openai.com/v1/models/gpt-4o-mini").mock(side_effect=httpx.ConnectError("offline"))
    r = await client.put("/api/v1/settings", headers=h, json={"providers": [{"kind": "llm", "name": "openai", "model": "gpt-4o-mini", "api_key": "sk-x"}]})
    assert r.status_code == 200


async def test_cost_estimate_uses_the_users_model(client, engine):
    from app.database.session import session_factory
    from app.models import ProviderConfiguration
    t = await register_user(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    async with session_factory()() as db:
        db.add(ProviderConfiguration(user_id=t["user"]["id"], kind="llm", name="ollama", model="llama3.1", is_default=True))
        await db.commit()
    b = (await client.post("/api/v1/blogs", headers=h, json={"topic": "A topic to estimate"})).json()
    r = await client.post(f"/api/v1/blogs/{b['id']}/research/start", headers=h, json={})
    est = r.json()["estimate"]
    assert est["provider"] == "ollama" and est["model"] == "llama3.1" and est["estimated_cost_usd"] == 0.0
