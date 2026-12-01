from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.core.config import get_settings
from app.models import ProviderConfiguration, UserPreferences
from app.providers.validate import check_llm_model
from app.security.crypto import decrypt_secret, encrypt_secret, mask_secret

router = APIRouter(prefix="/settings", tags=["settings"])
VALID = {"llm": {"openai", "gemini", "ollama"}, "search": {"tavily", "brave"}, "image": {"openai"}}


class ProviderIn(BaseModel):
    kind: str = Field(pattern="^(llm|search|image)$")
    name: str
    model: str | None = Field(default=None, max_length=120)
    api_key: str | None = Field(default=None, max_length=500, description="Write-only. Omit to keep the stored key; empty string clears it.")
    is_default: bool = True


class PrefsIn(BaseModel):
    default_style: str | None = None
    default_depth: str | None = Field(default=None, pattern="^(quick|standard|deep)$")
    default_length: str | None = None
    default_language: str | None = Field(default=None, max_length=16)
    max_tokens_per_run: int | None = Field(default=None, ge=10_000, le=5_000_000)
    budget_limit_usd: float | None = Field(default=None, ge=0)
    warn_cost_usd: float | None = Field(default=None, ge=0)
    agent_models: dict[str, str] | None = None
    llm_fallback_models: list[str] | None = None


class SettingsIn(BaseModel):
    providers: list[ProviderIn] = []
    preferences: PrefsIn | None = None


async def _view(db, uid: str) -> dict:
    s = get_settings()
    rows = (await db.execute(select(ProviderConfiguration).where(ProviderConfiguration.user_id == uid))).scalars().all()
    prefs = (await db.execute(select(UserPreferences).where(UserPreferences.user_id == uid))).scalar_one()
    return {
        "providers": [{"kind": r.kind, "name": r.name, "model": r.model, "is_default": r.is_default,
                       "api_key": mask_secret(decrypt_secret(r.encrypted_api_key)) if r.encrypted_api_key else None} for r in rows],
        "environment": {"openai_key": bool(s.openai_api_key), "gemini_key": bool(s.google_api_key), "tavily_key": bool(s.tavily_api_key),
                        "brave_key": bool(s.brave_api_key), "langsmith_tracing": s.langsmith_tracing,
                        "defaults": {"llm_provider": s.llm_provider, "llm_model": s.llm_model, "search_provider": s.search_provider}},
        "preferences": {k: getattr(prefs, k) for k in ("default_style", "default_depth", "default_length", "default_language", "max_tokens_per_run",
                                                       "budget_limit_usd", "warn_cost_usd", "agent_models", "llm_fallback_models")},
        "available": {k: sorted(v) for k, v in VALID.items()},
    }


@router.get("")
async def get_settings_view(db: DB, user: CurrentUser):
    return await _view(db, user.id)


@router.put("")
async def put_settings(body: SettingsIn, db: DB, user: CurrentUser):
    from app.core.errors import AppError  # noqa: F811
    for p in body.providers:
        if p.name not in VALID[p.kind]:
            raise AppError(f"Unsupported {p.kind} provider: {p.name}", code="validation_error", status_code=422)
        row = (await db.execute(select(ProviderConfiguration).where(ProviderConfiguration.user_id == user.id, ProviderConfiguration.kind == p.kind,
                                                                    ProviderConfiguration.name == p.name))).scalar_one_or_none()
        if row is None:
            row = ProviderConfiguration(user_id=user.id, kind=p.kind, name=p.name)
            db.add(row)
        new_model = p.model if p.model is not None else row.model
        if p.kind == "llm" and (p.model or p.api_key):
            key = p.api_key if p.api_key else (decrypt_secret(row.encrypted_api_key) if row.encrypted_api_key else None)
            key = key or {"openai": get_settings().openai_api_key, "gemini": get_settings().google_api_key}.get(p.name)
            chk = await check_llm_model(p.name, new_model or get_settings().llm_model, key)
            if chk.ok is False:  # block saving a configuration that is known not to work
                raise AppError(f"Not saved: {chk.reason}", code="provider_check_failed", status_code=422)
        row.model = new_model
        if p.api_key is not None:
            row.encrypted_api_key = encrypt_secret(p.api_key) if p.api_key else None
        if p.is_default:
            for other in (await db.execute(select(ProviderConfiguration).where(ProviderConfiguration.user_id == user.id, ProviderConfiguration.kind == p.kind))).scalars():
                other.is_default = other is row
    if body.preferences:
        prefs = (await db.execute(select(UserPreferences).where(UserPreferences.user_id == user.id))).scalar_one()
        for k, v in body.preferences.model_dump(exclude_unset=True).items():
            setattr(prefs, k, v)
    await db.flush()
    return await _view(db, user.id)
