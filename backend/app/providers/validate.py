"""Pre-flight checks run when the user saves provider settings, so problems surface in Settings, not mid-run."""
from __future__ import annotations

from dataclasses import dataclass

import httpx


@dataclass
class Check:
    ok: bool | None  # None = could not verify (network); never blocks saving
    reason: str = ""


async def check_llm_model(provider: str, model: str, key: str | None, client: httpx.AsyncClient | None = None) -> Check:
    if provider not in ("openai", "gemini") or not model:
        return Check(None, "not checked for this provider")
    if not key:
        return Check(None, "no API key to check with")
    c = client or httpx.AsyncClient(timeout=10)
    try:
        if provider == "openai":
            r = await c.get(f"https://api.openai.com/v1/models/{model}", headers={"Authorization": f"Bearer {key}"})
        else:
            r = await c.get(f"https://generativelanguage.googleapis.com/v1beta/models/{model.removeprefix('models/')}", params={"key": key})
    except httpx.HTTPError:
        return Check(None, "could not reach the provider to verify")
    finally:
        if not client:
            await c.aclose()
    if r.status_code == 200:
        return Check(True)
    try:
        err = r.json().get("error", {})
        code = err.get("code") if isinstance(err.get("code"), str) else err.get("status", "")
        msg = (err.get("message") or "")[:160]
    except ValueError:
        code, msg = "", ""
    if r.status_code in (401, 403) or code in ("invalid_api_key", "expired_secret_key", "PERMISSION_DENIED", "UNAUTHENTICATED"):
        return Check(False, f"the provider rejected the API key ({code or r.status_code}): {msg}")
    if r.status_code in (400, 404):
        return Check(False, f"model '{model}' is not available for this key ({code or r.status_code})")
    return Check(None, f"provider returned HTTP {r.status_code}")
