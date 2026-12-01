"""Builds the per-user dependency bundle (LLM / search / image / fetcher) from env + encrypted user settings."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.extraction.fetcher import PoliteFetcher
from app.graph.deps import Deps
from app.models import ProviderConfiguration, UserPreferences
from app.providers.image import build_image_provider
from app.providers.llm import LLMClient, build_backend
from app.search.arxiv import ArxivSearch
from app.search.factory import build_search_provider
from app.security.crypto import decrypt_secret


async def _cfg(db: AsyncSession, user_id: str, kind: str) -> ProviderConfiguration | None:
    rows = (await db.execute(select(ProviderConfiguration).where(
        ProviderConfiguration.user_id == user_id, ProviderConfiguration.kind == kind)
        .order_by(ProviderConfiguration.is_default.desc()))).scalars().all()
    return rows[0] if rows else None


async def build_deps(sm: async_sessionmaker[AsyncSession], user_id: str, project_id: str) -> Deps:
    s = get_settings()
    async with sm() as db:
        llm_c = await _cfg(db, user_id, "llm")
        search_c = await _cfg(db, user_id, "search")
        image_c = await _cfg(db, user_id, "image")
        prefs = (await db.execute(select(UserPreferences).where(UserPreferences.user_id == user_id))).scalar_one_or_none()
    key = lambda c: decrypt_secret(c.encrypted_api_key) if c and c.encrypted_api_key else None  # noqa: E731
    provider = llm_c.name if llm_c else s.llm_provider
    model = (llm_c.model if llm_c and llm_c.model else s.llm_model)
    deps = Deps(
        sm=sm,
        llm=LLMClient(build_backend(provider, key(llm_c)), model,
                      fallback_models=(prefs.llm_fallback_models if prefs and prefs.llm_fallback_models else s.llm_fallback_models),
                      agent_models=(prefs.agent_models if prefs else {}) or {},
                      timeout=s.llm_timeout_s, max_retries=s.llm_max_retries,
                      token_budget=prefs.max_tokens_per_run if prefs else None),
        search=build_search_provider(search_c.name if search_c else None, key(search_c)),
        papers=ArxivSearch(), fetcher=PoliteFetcher(), image=None, media_dir=Path(s.media_dir), user_id=user_id,
        max_research_rounds=s.max_research_rounds, max_revision_cycles=s.max_revision_cycles,
        max_sources={"quick": s.max_sources_quick, "standard": s.max_sources_standard, "deep": s.max_sources_deep})
    try:
        ik = key(image_c) or (s.openai_api_key if (image_c.name if image_c else s.image_provider) == "openai" else None)
        if ik:
            deps.image = build_image_provider(image_c.name if image_c else None, ik, image_c.model if image_c else None)
    except Exception:  # noqa: BLE001 - image is optional
        deps.image = None
    _wire_mcp(deps, sm, project_id)
    if project_id:  # project-less calls (e.g. trend discovery) are not attributed to a blog
        deps.llm.sink = deps.usage_sink(project_id)
    return deps


def _wire_mcp(deps: Deps, sm, project_id: str) -> None:
    """Research agents reach search + extraction through the permissioned MCP client (logged to tool_executions)."""
    from app.mcp.adapters import McpSearchProvider, mcp_extractor
    from app.mcp.client import SecureMcpClient
    from app.mcp.research_server import ResearchContext, build_research_server
    from app.models import ToolExecution

    async def sink(rec: dict) -> None:
        async with sm() as db:
            db.add(ToolExecution(project_id=project_id or None, **rec))
            await db.commit()

    name = deps.search.name
    server = build_research_server(ResearchContext(deps.search, deps.papers, deps.fetcher))
    client = SecureMcpClient({"research": server}, sink=sink, rate_limit=200, timeout_s=120)
    deps.search = McpSearchProvider(client, name)
    deps.papers = McpSearchProvider(client, "arxiv") if deps.papers else None
    deps.extractor = mcp_extractor(client)
