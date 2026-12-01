"""Publishing-readiness report. Re-computed from the CURRENT article text (including user edits)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.guards import check_article
from app.graph.store import is_usable, key_maps, load_sources
from app.models import GeneratedArticle, GeneratedImage, SeoMetadata, VerifiedClaim


def _check(id_: str, label: str, passed: bool, detail: str = "", severity: str = "critical") -> dict:
    return {"id": id_, "label": label, "passed": passed, "detail": detail, "severity": severity}


async def build_validation_report(db: AsyncSession, project_id: str) -> dict:
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == project_id))).scalar_one_or_none()
    seo = (await db.execute(select(SeoMetadata).where(SeoMetadata.project_id == project_id))).scalar_one_or_none()
    imgs = (await db.execute(select(GeneratedImage).where(GeneratedImage.project_id == project_id,
                                                          GeneratedImage.is_selected))).scalars().all()
    checks: list[dict] = []
    if ga is None:
        return {"ready": False, "checks": [_check("content", "Article exists", False, "No article generated yet")]}
    srcs = await load_sources(db, project_id)
    _, id_to_key = key_maps(srcs)
    texts = {id_to_key[x.id]: x.extraction.text for x in srcs if is_usable(x)}
    rep = check_article(ga.body_markdown, texts)
    checks += [
        _check("title", "Title is present and valid", 5 <= len(ga.title.strip()) <= 200, ga.title[:80]),
        _check("content", "Content is not empty", ga.word_count >= 100, f"{ga.word_count} words"),
        _check("citations", "All citations point to usable sources", not rep.invalid_citations,
               f"invalid: {rep.invalid_citations}" if rep.invalid_citations else f"{rep.distinct_sources_cited} sources cited"),
        _check("quotes", "All quotations appear verbatim in a source", not rep.unverifiable_quotes,
               "; ".join(rep.unverifiable_quotes)[:200]),
        _check("originality", "No paragraph closely copies a source", not rep.overlapping_paragraphs,
               f"max 8-gram overlap {rep.max_overlap:.0%}"),
        _check("figures", "Numbers in the article appear in the sources", not rep.unsupported_numbers,
               ", ".join(rep.unsupported_numbers)[:200], "warning"),
        _check("source_diversity", "At least 2 distinct sources cited", rep.distinct_sources_cited >= 2,
               f"{rep.distinct_sources_cited}", "warning"),
        _check("seo", "SEO metadata exists", bool(seo and seo.seo_title and seo.meta_description and seo.slug),
               "" if seo else "missing"),
        _check("image", "Cover image present (or intentionally omitted)", bool(imgs), "no cover image", "warning"),
    ]
    statuses = [c for (c,) in (await db.execute(select(VerifiedClaim.status).where(VerifiedClaim.project_id == project_id))).all()]
    supported = sum(1 for c in statuses if c in ("verified", "partially_supported"))
    checks.append(_check("evidence", "Article rests on at least 4 supported claims", supported >= 4,
                         f"{supported} of {len(statuses)} claims supported by a verbatim source quote", "warning"))
    blockers = [i for i in (ga.editorial_review or {}).get("issues", []) if i.get("severity") == "blocker"]
    checks.append(_check("editorial", "No unresolved editorial blockers", not blockers,
                         "; ".join(b["description"] for b in blockers)[:200]))
    ready = all(c["passed"] for c in checks if c["severity"] == "critical")
    return {"ready": ready, "checks": checks, "integrity": rep.to_dict()}
