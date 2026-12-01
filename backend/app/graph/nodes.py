"""LangGraph nodes. Each node = one agent stage: loads inputs from the DB, calls the agent, persists results,
emits real progress events. Nodes are written to be safely re-executable (LangGraph resumes re-run the
interrupted node)."""
from __future__ import annotations

import asyncio
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import selectinload

from app.agents.assessment.agent import assess_sources
from app.agents.editorial.agent import review_article
from app.agents.guards import check_article, citations_in
from app.agents.image.agent import plan_cover_image
from app.agents.planning.agent import TopicRequest, plan_research
from app.agents.research.agent import canonicalise, run_web_research
from app.agents.seo.agent import generate_seo, seo_checklist
from app.agents.strategy.agent import build_outline
from app.agents.synthesis.agent import synthesize
from app.agents.verification.agent import verify_findings
from app.agents.writing.agent import revise_article, write_article
from app.database.base import utcnow
from app.extraction.pipeline import extract_url
from app.graph.deps import Deps, WorkflowCancelled, WorkflowError
from app.graph.state import BlogState
from app.graph.store import is_usable, key_maps, load_sources, to_view
from app.models import (
    AgentExecution,
    ArticleCitation,
    ArticleVersion,
    BlogOutline,
    BlogProject,
    BlogSection,
    BlogTopic,
    ExtractedArticle,
    GeneratedArticle,
    GeneratedImage,
    HumanApproval,
    ResearchFinding,
    ResearchPlan,
    ResearchSource,
    SearchQuery,
    SeoMetadata,
    SourceAssessment,
    VerifiedClaim,
)
from app.providers.image import ImageError
from app.providers.llm import LLMAuthError, LLMBudgetExceeded, LLMError, LLMModelError
from app.search.base import SearchAuthError

STYLE_LABEL = {"news": "news-style", "beginner": "beginner-friendly", "thought_leadership": "thought leadership"}


def _deps(config) -> Deps:
    return config["configurable"]["deps"]


def agent_node(agent: str, stage: str, status: str | None = None):
    """Wraps a node with cancellation checks, execution tracking and start/finish/fail events."""
    def deco(fn):
        async def wrapper(state: BlogState, config: RunnableConfig):
            d, pid = _deps(config), state["project_id"]
            await d.check_cancel(pid)
            await d.set_stage(pid, stage, status)
            async with d.sm() as s:
                ex = AgentExecution(project_id=pid, agent=agent, started_at=utcnow(),
                                    attempt=1 + (await s.execute(select(func.count()).where(
                                        AgentExecution.project_id == pid, AgentExecution.agent == agent))).scalar_one())
                s.add(ex)
                await s.commit()
                ex_id = ex.id
            await d.emit(pid, "agent_started", f"{agent} started", agent=agent, data={"stage": stage})
            try:
                out = await fn(state, d)
            except WorkflowCancelled:
                raise
            except BaseException as e:
                if type(e).__name__ in ("GraphInterrupt", "GraphBubbleUp"):
                    async with d.sm() as s:  # waiting for a human is not a failure
                        await s.execute(update(AgentExecution).where(AgentExecution.id == ex_id).values(
                            status="succeeded", finished_at=utcnow()))
                        await s.commit()
                    raise
                async with d.sm() as s:
                    await s.execute(update(AgentExecution).where(AgentExecution.id == ex_id).values(
                        status="failed", finished_at=utcnow(), error=str(e)[:1000]))
                    await s.commit()
                await d.emit(pid, "agent_failed", f"{agent} failed: {str(e)[:300]}", agent=agent)
                if isinstance(e, LLMAuthError | SearchAuthError):
                    raise WorkflowError(f"{agent}: {e}. Check Settings → API configuration.") from e
                if isinstance(e, LLMModelError):
                    raise WorkflowError(f"{agent}: {e}. Choose a different model in Settings.") from e
                if isinstance(e, LLMBudgetExceeded):
                    raise WorkflowError(f"Token budget reached during {agent}.") from e
                raise
            async with d.sm() as s:
                await s.execute(update(AgentExecution).where(AgentExecution.id == ex_id).values(
                    status="succeeded", finished_at=utcnow()))
                await s.commit()
            await d.emit(pid, "agent_completed", f"{agent} completed", agent=agent)
            return out
        wrapper.__name__ = fn.__name__  # no functools.wraps: LangGraph must see the (state, config) signature
        return wrapper
    return deco


async def _topic_req(d: Deps, pid: str) -> tuple[TopicRequest, BlogTopic]:
    async with d.sm() as s:
        t = (await s.execute(select(BlogTopic).where(BlogTopic.project_id == pid))).scalar_one()
    return TopicRequest(t.topic, t.audience, t.style, t.depth, t.freshness, t.word_count_target, t.language,
                        t.instructions, t.preferred_domains or [], t.blocked_domains or []), t


# ───────────────────────── 1-2. planning ─────────────────────────
@agent_node("planner", "planning", "researching")
async def plan_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, _ = await _topic_req(d, pid)
    plan = await plan_research(d.llm, req, state.get("plan_feedback"))
    async with d.sm() as s:
        n = (await s.execute(select(func.count()).where(ResearchPlan.project_id == pid))).scalar_one()
        row = ResearchPlan(project_id=pid, version=n + 1, category=plan.category, objective=plan.objective,
                           subtopics=plan.subtopics, research_questions=plan.research_questions,
                           source_preferences=plan.source_preferences, freshness_notes=plan.freshness_notes,
                           expected_structure=plan.expected_structure)
        s.add(row)
        await s.flush()
        round_ = state.get("research_round", 1)
        for q in plan.search_queries:
            s.add(SearchQuery(project_id=pid, plan_id=row.id, query=q.query, kind=q.kind, round=round_))
        proj = await s.get(BlogProject, pid)
        proj.category = plan.category
        await s.commit()
    await d.emit(pid, "plan_created", plan.objective, agent="planner", data={
        "category": plan.category, "questions": plan.research_questions, "subtopics": plan.subtopics,
        "queries": [q.model_dump() for q in plan.search_queries]})
    return {"plan_feedback": None, "research_round": round_}


async def plan_approval_node(state: BlogState, config: RunnableConfig):
    d, pid = _deps(config), state["project_id"]
    _, topic = await _topic_req(d, pid)
    if topic.auto_approve_plan:
        decision = {"decision": "approve", "auto": True}
    else:
        await d.set_stage(pid, "awaiting_plan_approval", "review_required")
        await d.emit(pid, "approval_requested", "Research plan is ready for your review", data={"kind": "plan"})
        decision = interrupt({"kind": "plan"})
    async with d.sm() as s:
        plan = (await s.execute(select(ResearchPlan).where(ResearchPlan.project_id == pid)
                                .order_by(ResearchPlan.version.desc()))).scalars().first()
        if decision.get("decision") == "approve":
            plan.approved_at = utcnow()
            if decision.get("auto"):
                s.add(HumanApproval(project_id=pid, user_id=d.user_id, kind="plan", decision="approved",
                                    feedback="auto-approved by user setting"))
        await s.commit()
    if decision.get("decision") == "approve":
        await d.set_stage(pid, "plan_approved", "researching")
        return {"plan_feedback": None}
    return {"plan_feedback": decision.get("feedback") or "Please improve the plan.",
            "plan_revisions": state.get("plan_revisions", 0) + 1}


def route_after_plan_approval(state: BlogState) -> str:
    if state.get("plan_feedback") and state.get("plan_revisions", 0) <= 3:
        return "plan"
    return "web_search"


# ───────────────────────── 3. search ─────────────────────────
@agent_node("web_research", "searching", "researching")
async def search_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, _ = await _topic_req(d, pid)
    round_ = state.get("research_round", 1)
    async with d.sm() as s:
        pending = (await s.execute(select(SearchQuery).where(SearchQuery.project_id == pid,
                                                             SearchQuery.status == "pending"))).scalars().all()
        existing = {canonicalise(u) for (u,) in (await s.execute(select(ResearchSource.url).where(
            ResearchSource.project_id == pid))).all()}
        n_existing = len(existing)
    if not pending:
        return {}
    limits = d.max_sources or {"quick": 6, "standard": 12, "deep": 24}
    budget = max(0, limits[req.depth] - n_existing) if round_ > 1 else limits[req.depth]
    by_text = {q.query: q for q in pending}

    async def on_query(oc):
        await d.emit(pid, "search_query", oc.query, agent="web_research", data={
            "kind": oc.kind, "status": oc.status, "results": oc.count, "error": oc.error})

    out = await run_web_research([(q.query, q.kind) for q in pending], web=d.search, papers=d.papers,
                                 freshness=req.freshness, preferred=req.preferred_domains, blocked=req.blocked_domains,
                                 max_sources=budget, exclude_urls=existing, on_query=on_query)
    provider = getattr(d.search, "name", "")
    async with d.sm() as s:
        for oc in out.queries:
            q = by_text[oc.query]
            await s.execute(update(SearchQuery).where(SearchQuery.id == q.id).values(
                status=oc.status, result_count=oc.count, error=oc.error, provider=provider))
        for r, qtext in out.results:
            s.add(ResearchSource(project_id=pid, url=r.url, canonical_url=canonicalise(r.url), domain=r.domain,
                                 title=r.title, publisher=r.publisher, snippet=r.snippet, published_at=r.published_at,
                                 date_status="reported" if r.published_at else "unknown", retrieved_at=utcnow(),
                                 search_rank=r.rank, search_score=r.score, found_by_query_id=by_text[qtext].id))
        await s.commit()
    await d.record_usage(pid, "search", provider, units=len(pending), agent="web_research")
    for r, _ in out.results:
        await d.emit(pid, "source_found", r.title or r.url, agent="web_research", data={
            "url": r.url, "domain": r.domain, "published_at": r.published_at.isoformat() if r.published_at else None})
    if out.all_failed:
        errs = {q.error for q in out.queries if q.error}
        raise WorkflowError("All search queries failed: " + "; ".join(sorted(errs))[:400])
    if not out.results and n_existing == 0:
        raise WorkflowError("Search returned no sources within the requested freshness window/filters. "
                            "Try a wider freshness window or different topic wording.")
    await d.emit(pid, "search_summary", f"{len(out.results)} new sources", agent="web_research",
                 data={"new_sources": len(out.results), "dropped_stale": out.dropped_stale, "dropped_low_value": out.dropped_low_value})
    return {}


# ───────────────────────── 4. extraction ─────────────────────────
@agent_node("extraction", "extracting", "researching")
async def extract_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    async with d.sm() as s:
        todo = [(x.id, x.url) for x in await load_sources(s, pid) if x.extraction is None and not x.excluded]
    sem = asyncio.Semaphore(4)

    async def one(sid: str, url: str):
        async with sem:
            await d.check_cancel(pid)
            return sid, await (d.extractor(url) if d.extractor else extract_url(url, d.fetcher))

    done = 0
    for coro in asyncio.as_completed([one(i, u) for i, u in todo]):
        sid, o = await coro
        async with d.sm() as s:
            src = await s.get(ResearchSource, sid)
            dup = None
            if o.content_hash:
                dup = (await s.execute(select(ExtractedArticle.source_id).where(
                    ExtractedArticle.content_hash == o.content_hash, ExtractedArticle.source_id != sid,
                    ExtractedArticle.source_id.in_(select(ResearchSource.id).where(ResearchSource.project_id == pid))
                ))).scalars().first()
            s.add(ExtractedArticle(source_id=sid, status=o.status, status_detail=o.detail, content_type=o.content_type,
                                   text=o.text, headings=(o.doc.headings if o.doc else []),
                                   statistics=(o.doc.statistics if o.doc else []),
                                   content_hash=o.content_hash, injection_flags=o.injection_flags or []))
            if o.doc:
                if o.doc.published_at:  # an explicit date in page metadata beats the search-API-reported date
                    src.published_at, src.date_status = o.doc.published_at, "verified"
                src.updated_at_source = o.doc.updated_at or src.updated_at_source
                src.publisher = o.doc.publisher or src.publisher
                if o.doc.title and not src.title:
                    src.title = o.doc.title
                if o.doc.canonical_url:
                    src.canonical_url = o.doc.canonical_url
            if dup:
                src.duplicate_of_id = dup
            await s.commit()
        done += 1
        await d.emit(pid, "source_extracted", o.detail or "extracted", agent="extraction", data={
            "source_id": sid, "status": o.status, "chars": len(o.text), "duplicate": bool(dup),
            "injection_flags": len(o.injection_flags or [])})
    return {}


# ───────────────────────── 5. source quality ─────────────────────────
@agent_node("source_quality", "assessing_sources", "researching")
async def assess_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, _ = await _topic_req(d, pid)
    async with d.sm() as s:
        srcs = await load_sources(s, pid)
    key_to_id, id_to_key = key_maps(srcs)
    todo = [x for x in srcs if x.assessment is None and not x.excluded]
    if not todo:
        return {}
    ready = [x for x in todo if x.extraction and x.extraction.status == "ok" and x.duplicate_of_id is None]
    llm_out = {}
    if ready:
        views = [to_view(id_to_key[x.id], x) for x in ready]
        res = await assess_sources(d.llm, req.topic, views)
        llm_out = {a.source_key: a for a in res.assessments}
    cutoff = _cutoff(req.freshness)
    async with d.sm() as s:
        for x in todo:
            k = id_to_key[x.id]
            a = llm_out.get(k)
            conf, rel, typ, coi, why = ("low", "low", "unknown", None, "Not assessed by the model.")
            if a:
                conf, rel, typ, coi, why = a.confidence, a.relevance, a.source_type, a.conflicts_of_interest, a.rationale
            # Deterministic overrides (facts we can compute, not opinions):
            if x.duplicate_of_id:
                conf, why = "unusable", "Duplicate/syndicated copy of another source."
            elif not x.extraction or x.extraction.status != "ok":
                conf, why = "unusable", f"Content unavailable ({x.extraction.status if x.extraction else 'not fetched'}); metadata retained only."
            elif cutoff and x.date_status == "verified" and x.published_at and _aware(x.published_at) < cutoff:
                conf, why = "unusable", "Verified publication date is outside the requested freshness window."
            fresh = "unknown" if not x.published_at else ("fresh" if (datetime.now(UTC) - _aware(x.published_at)).days <= 90
                                                          else "recent" if (datetime.now(UTC) - _aware(x.published_at)).days <= 365 else "dated")
            s.add(SourceAssessment(source_id=x.id, confidence=conf, relevance=rel, source_type=typ,
                                   freshness=fresh, conflicts_of_interest=coi, rationale=why))
            await d.emit(pid, "source_assessed", f"{x.domain}: {conf}", agent="source_quality",
                         data={"source_id": x.id, "confidence": conf, "relevance": rel})
        await s.commit()
    async with d.sm() as s:
        usable = [x for x in await load_sources(s, pid) if is_usable(x)]
    if usable:
        top = max(((dom, sum(1 for u in usable if u.domain == dom)) for dom in {u.domain for u in usable}), key=lambda t: t[1])
        if len(usable) >= 4 and top[1] / len(usable) > 0.5:
            await d.emit(pid, "warning", f"Source diversity is low: {top[0]} supplies {top[1]}/{len(usable)} usable sources",
                         agent="source_quality")
    return {}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _cutoff(freshness: str):
    from app.search.base import freshness_cutoff
    return freshness_cutoff(freshness)


# ───────────────────────── 6. synthesis ─────────────────────────
@agent_node("synthesis", "synthesizing", "researching")
async def synthesize_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, _ = await _topic_req(d, pid)
    async with d.sm() as s:
        srcs = await load_sources(s, pid)
        plan = (await s.execute(select(ResearchPlan).where(ResearchPlan.project_id == pid)
                                .order_by(ResearchPlan.version.desc()))).scalars().first()
    key_to_id, id_to_key = key_maps(srcs)
    usable = [x for x in srcs if is_usable(x)]
    if not usable:
        raise WorkflowError("No usable sources: every source was unavailable, duplicate, excluded or unusable. "
                            "Check the Sources panel; try different freshness, domains or provider.")
    views = [to_view(id_to_key[x.id], x) for x in usable]
    out, dropped = await synthesize(d.llm, req.topic, plan.research_questions, views, req.audience)
    async with d.sm() as s:
        await s.execute(delete(ResearchFinding).where(ResearchFinding.project_id == pid))
        for f in out.findings:
            s.add(ResearchFinding(project_id=pid, kind=f.kind, statement=f.statement, theme=f.theme,
                                  source_ids=[key_to_id[k] for k in f.source_keys], supporting_excerpt=f.excerpt or None))
        await s.commit()
    await d.emit(pid, "findings", f"{len(out.findings)} findings synthesized", agent="synthesis",
                 data={"count": len(out.findings), "dropped_unsupported": dropped})
    return {}


# ───────────────────────── 7. verification ─────────────────────────
@agent_node("verification", "verifying", "researching")
async def verify_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    async with d.sm() as s:
        srcs = await load_sources(s, pid)
        findings = list((await s.execute(select(ResearchFinding).where(
            ResearchFinding.project_id == pid, ResearchFinding.kind != "gap").order_by(ResearchFinding.created_at, ResearchFinding.id))).scalars())
    key_to_id, id_to_key = key_maps(srcs)
    from app.agents.schemas import FindingItem
    items = [FindingItem(kind=f.kind, statement=f.statement, theme=f.theme or "",
                         source_keys=[id_to_key[i] for i in f.source_ids if i in id_to_key]) for f in findings]
    views = [to_view(id_to_key[x.id], x) for x in srcs if is_usable(x)]
    res = await verify_findings(d.llm, items, views)
    by_idx = {c.finding_index: c for c in res.claims}
    async with d.sm() as s:
        await s.execute(delete(VerifiedClaim).where(VerifiedClaim.project_id == pid))
        for i, f in enumerate(findings):
            c = by_idx.get(i)
            if c is None:  # model skipped it: unverified by definition
                s.add(VerifiedClaim(project_id=pid, finding_id=f.id, claim=f.statement, status="unverified",
                                    source_ids=f.source_ids, notes="Not assessed by verifier.", resolution="remove"))
                continue
            s.add(VerifiedClaim(
                project_id=pid, finding_id=f.id, claim=f.statement, status=c.status,
                source_ids=[key_to_id[k] for k in c.source_keys if k in key_to_id],
                contradicting_source_ids=[key_to_id[k] for k in c.contradicting_source_keys if k in key_to_id],
                evidence_quote=c.evidence_quote or None, notes=c.notes, resolution=c.resolution))
        await s.commit()
    counts: dict[str, int] = {}
    for c in res.claims:
        counts[c.status] = counts.get(c.status, 0) + 1
    await d.emit(pid, "verification", "claims verified", agent="verification", data={
        "counts": counts, "downgraded_by_quote_check": res.downgraded, "insufficient": res.insufficient})
    supported = counts.get("verified", 0) + counts.get("partially_supported", 0)
    round_ = state.get("research_round", 1)
    more = res.insufficient and res.followups and round_ < d.max_research_rounds
    if more:
        async with d.sm() as s:
            for q in res.followups[:6]:
                s.add(SearchQuery(project_id=pid, query=q.query, kind=q.kind, round=round_ + 1))
            await s.commit()
        await d.emit(pid, "additional_research", f"Evidence is thin; running research round {round_ + 1}",
                     agent="verification", data={"queries": [q.query for q in res.followups[:6]]})
        return {"insufficient_evidence": True, "research_round": round_ + 1}
    if supported == 0:
        raise WorkflowError("No claim could be verified against the sources, so no article was generated "
                            "(BlogFlow never writes from unsupported claims). Broaden the freshness window, "
                            "add preferred sources, or use deep research.")
    if res.insufficient:
        await d.emit(pid, "warning", "Evidence remains thin after the maximum research rounds; unsupported claims "
                     "will be left out and uncertain ones qualified.", agent="verification")
    return {"insufficient_evidence": False}


def route_after_verify(state: BlogState) -> str:
    return "web_search" if state.get("insufficient_evidence") else "outline"


# ───────────────────────── 8. outline ─────────────────────────
def _claims_for_writing(claims: list[VerifiedClaim], id_to_key: dict[str, str]):
    usable = [c for c in claims if c.status in ("verified", "partially_supported", "conflicting") and c.resolution != "remove"]
    lines, idx = [], {}
    for n, c in enumerate(usable):
        label = ("CONFLICT" if c.status == "conflicting" else "QUALIFY" if (c.status == "partially_supported"
                 or c.resolution == "qualify") else "VERIFIED")
        keys = ", ".join(id_to_key[i] for i in c.source_ids if i in id_to_key)
        other = ", ".join(id_to_key[i] for i in c.contradicting_source_ids if i in id_to_key)
        line = f"#{n} [{label}] {c.claim} (sources: {keys}{'; contradicted by: ' + other if other else ''})"
        if c.evidence_quote:
            line += f'\n    evidence: "{c.evidence_quote[:240]}"'
        if c.notes:
            line += f"\n    note: {c.notes[:200]}"
        lines.append(line)
        idx[n] = c
    return "\n".join(lines), idx


@agent_node("strategy", "outlining", "researching")
async def outline_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, topic = await _topic_req(d, pid)
    async with d.sm() as s:
        srcs = await load_sources(s, pid)
        claims = list((await s.execute(select(VerifiedClaim).where(VerifiedClaim.project_id == pid)
                                       .order_by(VerifiedClaim.created_at, VerifiedClaim.id))).scalars())
    key_to_id, id_to_key = key_maps(srcs)
    listing, idx = _claims_for_writing(claims, id_to_key)
    out = await build_outline(d.llm, topic=req.topic, audience=req.audience, style=req.style,
                              word_target=req.word_count_target, language=req.language, instructions=req.instructions,
                              claims_listing=listing, feedback=state.get("outline_feedback"))
    async with d.sm() as s:
        await s.execute(update(BlogOutline).where(BlogOutline.project_id == pid).values(is_current=False))
        v = (await s.execute(select(func.count()).where(BlogOutline.project_id == pid))).scalar_one() + 1
        o = BlogOutline(project_id=pid, version=v, title=out.title, alternative_titles=out.alternative_titles,
                        search_intent=out.search_intent, angle=out.angle, introduction_plan=out.introduction_plan,
                        conclusion_plan=out.conclusion_plan)
        s.add(o)
        await s.flush()
        for pos, sec in enumerate(out.sections):
            fids = [idx[i].finding_id for i in sec.finding_indexes if i in idx and idx[i].finding_id]
            sids = sorted({key_to_id[k] for k in sec.source_keys if k in key_to_id} |
                          {sid for i in sec.finding_indexes if i in idx for sid in idx[i].source_ids})
            s.add(BlogSection(outline_id=o.id, position=pos, level=sec.level, heading=sec.heading,
                              key_points=sec.key_points, finding_ids=fids, source_ids=sids, wants_table=sec.wants_table))
        proj = await s.get(BlogProject, pid)
        proj.title = out.title
        await s.commit()
    await d.emit(pid, "outline_created", out.title, agent="strategy", data={"sections": len(out.sections)})
    return {"outline_feedback": None}


async def outline_approval_node(state: BlogState, config: RunnableConfig):
    d, pid = _deps(config), state["project_id"]
    _, topic = await _topic_req(d, pid)
    if topic.auto_approve_outline:
        decision = {"decision": "approve", "auto": True}
    else:
        await d.set_stage(pid, "awaiting_outline_approval", "review_required")
        await d.emit(pid, "approval_requested", "Outline is ready for your review", data={"kind": "outline"})
        decision = interrupt({"kind": "outline"})
    if decision.get("decision") == "approve":
        async with d.sm() as s:
            o = (await s.execute(select(BlogOutline).where(BlogOutline.project_id == pid, BlogOutline.is_current))).scalars().first()
            o.approved_at = utcnow()
            if decision.get("auto"):
                s.add(HumanApproval(project_id=pid, user_id=d.user_id, kind="outline", decision="approved",
                                    feedback="auto-approved by user setting"))
            await s.commit()
        await d.set_stage(pid, "outline_approved", "writing")
        return {"outline_feedback": None}
    return {"outline_feedback": decision.get("feedback") or "Please improve the outline.",
            "outline_revisions": state.get("outline_revisions", 0) + 1}


def route_after_outline_approval(state: BlogState) -> str:
    if state.get("outline_feedback") and state.get("outline_revisions", 0) <= 3:
        return "outline"
    return "write"


# ───────────────────────── 9. writing / review / revision ─────────────────────────
def _outline_text(o: BlogOutline, id_to_key: dict[str, str]) -> str:
    lines = [f"Title: {o.title}", f"Search intent: {o.search_intent}", f"Angle: {o.angle}",
             f"Introduction plan: {o.introduction_plan}"]
    for s in sorted(o.sections, key=lambda x: x.position):
        keys = ", ".join(id_to_key[i] for i in s.source_ids if i in id_to_key)
        lines.append(f"{'#' * s.level} {s.heading}" + (" [include a comparison table]" if s.wants_table else "")
                     + f"\n   points: {'; '.join(s.key_points)}\n   sources: {keys}")
    lines.append(f"Conclusion plan: {o.conclusion_plan}")
    return "\n".join(lines)


def _wc(md: str) -> int:
    return len(re.findall(r"\b[\w'’-]+\b", re.sub(r"[#>*|`\-]", " ", md)))


async def _save_article(d: Deps, pid: str, art, origin: str, note: str | None = None, key_to_id=None,
                        cycles: int | None = None) -> GeneratedArticle:
    async with d.sm() as s:
        ga = (await s.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one_or_none()
        if ga is None:
            ga = GeneratedArticle(project_id=pid, current_version=0)
            s.add(ga)
            await s.flush()
        ga.current_version += 1
        ga.title, ga.body_markdown, ga.summary = art.title, art.body_markdown, art.summary
        ga.faq = [f.model_dump() for f in art.faq]
        ga.social_description = art.social_description
        ga.word_count = _wc(art.body_markdown)
        if cycles is not None:
            ga.revision_cycles = cycles
        s.add(ArticleVersion(article_id=ga.id, version=ga.current_version, title=art.title,
                             body_markdown=art.body_markdown, origin=origin, note=note))
        proj = await s.get(BlogProject, pid)
        proj.title = art.title
        await _rebuild_citations(s, ga, key_to_id or {})
        await s.commit()
        return ga


async def _rebuild_citations(s, ga: GeneratedArticle, key_to_id: dict[str, str]) -> None:
    await s.execute(delete(ArticleCitation).where(ArticleCitation.article_id == ga.id))
    seen: list[str] = []
    for k in citations_in(ga.body_markdown) + [k for f in ga.faq for k in citations_in(f.get("answer", ""))]:
        if k in key_to_id and k not in seen:
            seen.append(k)
    for n, k in enumerate(seen, 1):
        s.add(ArticleCitation(article_id=ga.id, number=n, source_id=key_to_id[k]))


async def _evidence(d: Deps, pid: str):
    async with d.sm() as s:
        srcs = await load_sources(s, pid)
        claims = list((await s.execute(select(VerifiedClaim).where(VerifiedClaim.project_id == pid)
                                       .order_by(VerifiedClaim.created_at, VerifiedClaim.id))).scalars())
    key_to_id, id_to_key = key_maps(srcs)
    listing, _ = _claims_for_writing(claims, id_to_key)
    heads = "\n".join(to_view(id_to_key[x.id], x, with_text=False).header() for x in srcs if is_usable(x))
    texts = {id_to_key[x.id]: x.extraction.text for x in srcs if is_usable(x)}
    return f"SOURCES:\n{heads}\n\nCLAIMS:\n{listing}", texts, key_to_id


@agent_node("writer", "writing", "writing")
async def write_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, _ = await _topic_req(d, pid)
    evidence, _, key_to_id = await _evidence(d, pid)
    async with d.sm() as s:
        srcs = await load_sources(s, pid)
        _, id_to_key = key_maps(srcs)
        o = (await s.execute(select(BlogOutline).where(BlogOutline.project_id == pid, BlogOutline.is_current)
                             .options(selectinload(BlogOutline.sections))
                             )).scalars().first()
        if o is None or o.approved_at is None:
            raise WorkflowError("The writer requires an approved outline.")
        outline_text = _outline_text(o, id_to_key)
        title = o.title
    art = await write_article(d.llm, title=title, outline_text=outline_text, evidence=evidence, audience=req.audience,
                              style=STYLE_LABEL.get(req.style, req.style), word_target=req.word_count_target,
                              language=req.language, instructions=req.instructions)
    await _save_article(d, pid, art, "ai_draft", key_to_id=key_to_id, cycles=0)
    await d.emit(pid, "article_written", art.title, agent="writer", data={"words": _wc(art.body_markdown)})
    return {"revision_cycles": 0}


@agent_node("editorial", "reviewing", "writing")
async def review_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, _ = await _topic_req(d, pid)
    evidence, texts, _ = await _evidence(d, pid)
    async with d.sm() as s:
        ga = (await s.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one()
    rep = check_article(ga.body_markdown, texts)
    notes = []
    if rep.invalid_citations:
        notes.append(f"Invalid citation keys: {rep.invalid_citations}")
    if rep.unverifiable_quotes:
        notes.append(f"Quotations not found in any source: {rep.unverifiable_quotes}")
    if rep.unsupported_numbers:
        notes.append(f"Figures not found in sources: {rep.unsupported_numbers}")
    if rep.overlapping_paragraphs:
        notes.append(f"Paragraphs too close to source text: {rep.overlapping_paragraphs}")
    if rep.uncited_paragraphs:
        notes.append(f"{rep.uncited_paragraphs} substantive paragraphs carry no citation")
    ed = await review_article(d.llm, title=ga.title, body=ga.body_markdown, evidence=evidence, audience=req.audience,
                              style=req.style, word_target=req.word_count_target, word_count=ga.word_count,
                              integrity_notes=notes)
    severe = [i for i in ed.issues if i.severity in ("blocker", "major")]
    needs = rep.blocking or bool(rep.unsupported_numbers) or ed.verdict == "needs_revision" and bool(severe)
    async with d.sm() as s:
        ga = (await s.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one()
        ga.editorial_review = {**ed.model_dump(), "integrity_notes": notes,
                               "note": "Assessment is model judgement plus deterministic checks; no numeric score."}
        ga.originality_report = rep.to_dict()
        await s.commit()
    cycles = state.get("revision_cycles", 0)
    await d.emit(pid, "editorial_review", ed.assessment[:300], agent="editorial", data={
        "verdict": ed.verdict, "issues": len(ed.issues), "integrity_blocking": rep.blocking, "cycle": cycles})
    return {"needs_revision": needs and cycles < d.max_revision_cycles}


def route_after_review(state: BlogState) -> str:
    return "revise" if state.get("needs_revision") else "seo"


@agent_node("writer_revision", "revising", "writing")
async def revise_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, _ = await _topic_req(d, pid)
    evidence, _, key_to_id = await _evidence(d, pid)
    async with d.sm() as s:
        ga = (await s.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one()
        review = ga.editorial_review or {}
    from app.agents.schemas import ArticleOut, EditorialIssue, FaqItem
    issues = [EditorialIssue(**i) for i in review.get("issues", []) if i["severity"] in ("blocker", "major", "minor")]
    art = ArticleOut(title=ga.title, body_markdown=ga.body_markdown, summary=ga.summary,
                     faq=[FaqItem(**f) for f in ga.faq], social_description=ga.social_description)
    revised = await revise_article(d.llm, article=art, issues=issues, evidence=evidence,
                                   style=STYLE_LABEL.get(req.style, req.style), language=req.language,
                                   integrity_notes=review.get("integrity_notes", []))
    cycles = state.get("revision_cycles", 0) + 1
    await _save_article(d, pid, revised, "ai_revision", f"Editorial revision {cycles}", key_to_id, cycles)
    await d.emit(pid, "article_revised", f"Revision cycle {cycles}", agent="writer_revision", data={"cycle": cycles})
    return {"revision_cycles": cycles}


# ───────────────────────── 10-12. SEO, image, validation ─────────────────────────
@agent_node("seo", "optimizing_seo", "writing")
async def seo_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    req, _ = await _topic_req(d, pid)
    async with d.sm() as s:
        ga = (await s.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one()
        srcs = await load_sources(s, pid)
        cats = [c for (c,) in (await s.execute(select(BlogProject.category).where(
            BlogProject.user_id == d.user_id, BlogProject.category.is_not(None)).distinct())).all()]
    _, id_to_key = key_maps(srcs)
    keys = [id_to_key[x.id] for x in srcs if is_usable(x)]
    seo = await generate_seo(d.llm, title=ga.title, body=ga.body_markdown, topic=req.topic, audience=req.audience,
                             language=req.language, source_keys=keys, existing_categories=cats)
    async with d.sm() as s:
        row = (await s.execute(select(SeoMetadata).where(SeoMetadata.project_id == pid))).scalar_one_or_none()
        if row is None:
            row = SeoMetadata(project_id=pid)
            s.add(row)
        for k, v in seo.model_dump().items():
            if k != "external_link_suggestions":
                setattr(row, k, v)
        row.external_link_suggestions = [{"source_key": k, "url": next((x.url for x in srcs if id_to_key[x.id] == k), None),
                                          "title": next((x.title for x in srcs if id_to_key[x.id] == k), None)}
                                         for k in seo.external_link_suggestions]
        row.checklist = seo_checklist(title=ga.title, body=ga.body_markdown, seo_title=seo.seo_title,
                                      meta=seo.meta_description, slug=seo.slug, primary=seo.primary_keyword,
                                      has_image=False, image_alt="", word_count=ga.word_count,
                                      word_target=req.word_count_target,
                                      internal_suggestions=len(seo.internal_link_suggestions))
        proj = await s.get(BlogProject, pid)
        proj.category = seo.category or proj.category
        await s.commit()
    await d.emit(pid, "seo_generated", seo.seo_title, agent="seo")
    return {}


@agent_node("cover_image", "generating_image", "writing")
async def image_node(state: BlogState, d: Deps):
    pid = state["project_id"]
    async with d.sm() as s:
        ga = (await s.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one()
    if d.image is None:
        await d.emit(pid, "warning", "Cover image skipped: no image provider configured. You can upload an image or "
                     "configure a provider in Settings.", agent="cover_image")
        return {}
    try:
        plan = await plan_cover_image(d.llm, title=ga.title, summary=ga.summary)
        img = await d.image.generate(plan.prompt)
    except (ImageError, LLMError) as e:  # never fail the workflow for the image
        await d.emit(pid, "warning", f"Cover image unavailable: {str(e)[:200]}", agent="cover_image")
        return {}
    folder = Path(d.media_dir) / pid
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}.png"
    path.write_bytes(img.data)
    await d.record_usage(pid, "image", img.provider, 1, "cover_image")
    async with d.sm() as s:
        await s.execute(update(GeneratedImage).where(GeneratedImage.project_id == pid).values(is_selected=False))
        s.add(GeneratedImage(project_id=pid, origin="generated", prompt=plan.prompt, provider=img.provider,
                             file_path=str(path), mime_type=img.mime, alt_text=plan.alt_text, is_selected=True))
        await s.commit()
    await d.emit(pid, "image_generated", plan.concept[:200], agent="cover_image")
    return {}


@agent_node("final_validation", "validating", "writing")
async def validate_node(state: BlogState, d: Deps):
    from app.services.validation import build_validation_report
    pid = state["project_id"]
    async with d.sm() as s:
        report = await build_validation_report(s, pid)
        ga = (await s.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one()
        ga.validation_report = report
        await s.execute(update(BlogProject).where(BlogProject.id == pid).values(
            status="review_required", workflow_stage="ready_for_review"))
        await s.commit()
    await d.emit(pid, "workflow_completed", "Ready for your review", data={"ready_to_publish": report["ready"]})
    return {"execution_status": "completed"}

