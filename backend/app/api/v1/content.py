from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.common import BASE_RULES
from app.agents.editorial.agent import review_article
from app.agents.guards import check_article
from app.api.deps import DB, CurrentUser, OwnedProject
from app.api.deps_llm import make_deps
from app.core.errors import Conflict, NotFound
from app.database.base import utcnow
from app.graph.nodes import _evidence, _rebuild_citations, _wc
from app.graph.store import key_maps, load_sources
from app.models import ArticleVersion, GeneratedArticle
from app.providers.llm import LLMAuthError, LLMError
from app.services.render import render_project, to_markdown_export
from app.services.validation import build_validation_report

router = APIRouter(prefix="/blogs/{blog_id}", tags=["content"])


async def _article(db, project_id: str) -> GeneratedArticle:
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == project_id))).scalar_one_or_none()
    if not ga:
        raise NotFound("No article has been generated yet")
    return ga


def _out(ga: GeneratedArticle, rendered=None) -> dict:
    d = {"id": ga.id, "title": ga.title, "body_markdown": ga.body_markdown, "summary": ga.summary, "faq": ga.faq,
         "social_description": ga.social_description, "word_count": ga.word_count, "version": ga.current_version,
         "editorial_review": ga.editorial_review, "originality_report": ga.originality_report,
         "validation_report": ga.validation_report, "updated_at": ga.updated_at}
    if rendered:
        d["reading_minutes"] = rendered.reading_minutes
        d["references"] = [r.__dict__ for r in rendered.references]
    return d


@router.get("/content")
async def get_content(project: OwnedProject, db: DB):
    ga = await _article(db, project.id)
    r, _, _ = await render_project(db, project.id)
    return _out(ga, r)


class ContentIn(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    body_markdown: str = Field(max_length=200_000)
    base_version: int = Field(description="The version this edit was based on; stale saves are rejected, never merged silently.")
    origin: Literal["user_edit", "ai_edit_accepted"] = "user_edit"
    note: str | None = Field(default=None, max_length=300)
    autosave: bool = False


@router.put("/content")
async def save_content(body: ContentIn, project: OwnedProject, db: DB):
    ga = await _article(db, project.id)
    if body.base_version != ga.current_version:
        raise Conflict(f"The article changed (now v{ga.current_version}, you edited v{body.base_version}). "
                       "Reload to see the latest version before saving.", code="version_conflict")
    title = body.title or ga.title
    last = (await db.execute(select(ArticleVersion).where(ArticleVersion.article_id == ga.id, ArticleVersion.version == ga.current_version))).scalar_one()
    coalesce = (body.autosave and last.origin == "user_edit" and body.origin == "user_edit"
                and (utcnow() - (last.updated_at if last.updated_at.tzinfo else last.updated_at.replace(tzinfo=utcnow().tzinfo))).total_seconds() < 600)
    if coalesce:  # autosave bursts update the newest user-edit version instead of flooding history
        last.title, last.body_markdown = title, body.body_markdown
    else:
        ga.current_version += 1
        db.add(ArticleVersion(article_id=ga.id, version=ga.current_version, title=title, body_markdown=body.body_markdown,
                              origin=body.origin, note=body.note))
    ga.title, ga.body_markdown, ga.word_count = title, body.body_markdown, _wc(body.body_markdown)
    project.title = title
    srcs = await load_sources(db, project.id)
    key_to_id, _ = key_maps(srcs)
    await _rebuild_citations(db, ga, key_to_id)
    if project.status in ("published", "scheduled"):
        pass  # edits to a live post are not pushed automatically; user must republish
    elif project.status == "review_required" and body.origin == "user_edit":
        project.status = "draft"
    await db.flush()
    ga.validation_report = await build_validation_report(db, project.id)
    return {"version": ga.current_version, "word_count": ga.word_count, "validation": ga.validation_report}


@router.get("/content/versions")
async def versions(project: OwnedProject, db: DB):
    ga = await _article(db, project.id)
    rows = (await db.execute(select(ArticleVersion).where(ArticleVersion.article_id == ga.id).order_by(ArticleVersion.version.desc()))).scalars().all()
    return {"current": ga.current_version, "items": [{"version": v.version, "origin": v.origin, "note": v.note, "title": v.title,
                                                       "created_at": v.created_at, "words": len(v.body_markdown.split())} for v in rows]}


@router.get("/content/versions/{version}")
async def get_version(version: int, project: OwnedProject, db: DB):
    ga = await _article(db, project.id)
    v = (await db.execute(select(ArticleVersion).where(ArticleVersion.article_id == ga.id, ArticleVersion.version == version))).scalar_one_or_none()
    if not v:
        raise NotFound("Version not found")
    return {"version": v.version, "title": v.title, "body_markdown": v.body_markdown, "origin": v.origin}


@router.post("/content/versions/{version}/restore")
async def restore(version: int, project: OwnedProject, db: DB):
    """Restoring creates a NEW version; nothing in history is ever lost."""
    ga = await _article(db, project.id)
    v = (await db.execute(select(ArticleVersion).where(ArticleVersion.article_id == ga.id, ArticleVersion.version == version))).scalar_one_or_none()
    if not v:
        raise NotFound("Version not found")
    ga.current_version += 1
    ga.title, ga.body_markdown, ga.word_count = v.title, v.body_markdown, _wc(v.body_markdown)
    db.add(ArticleVersion(article_id=ga.id, version=ga.current_version, title=v.title, body_markdown=v.body_markdown,
                          origin="restore", note=f"Restored from v{version}"))
    key_to_id, _ = key_maps(await load_sources(db, project.id))
    await _rebuild_citations(db, ga, key_to_id)
    await db.flush()
    return {"version": ga.current_version}


class RewriteIn(BaseModel):
    action: Literal["rewrite", "clarity", "simplify", "professional", "conversational", "expand", "shorten", "grammar",
                    "examples", "context", "regenerate_section"]
    selection: str = Field(min_length=1, max_length=12000)
    instruction: str | None = Field(default=None, max_length=500)


ACTIONS = {
    "rewrite": "Rewrite the passage with fresh wording, same meaning.",
    "clarity": "Improve clarity and flow without changing meaning.",
    "simplify": "Simplify the explanation for a less technical reader.",
    "professional": "Make the tone more professional.",
    "conversational": "Make the tone more conversational.",
    "expand": "Expand the passage with relevant detail drawn ONLY from the evidence provided.",
    "shorten": "Shorten the passage, keeping every key point.",
    "grammar": "Fix grammar, spelling and punctuation only.",
    "examples": "Add a concrete example that is supported by the evidence provided; if none is supported, say so briefly.",
    "context": "Add relevant context supported by the evidence provided.",
    "regenerate_section": "Regenerate this section from the evidence provided.",
}


@router.post("/content/rewrite")
async def rewrite(body: RewriteIn, project: OwnedProject, db: DB, user: CurrentUser, request: Request):
    """Returns a SUGGESTION. Nothing is saved: the client shows a diff and the user accepts (PUT /content) or rejects."""
    d = await make_deps(request, user.id, project.id)
    evidence, texts, _ = await _evidence(d, project.id)
    system = BASE_RULES + f"""
ROLE: Editing assistant. Task: {ACTIONS[body.action]}
Return ONLY the replacement text (Markdown), nothing else. Preserve existing [S#] citation markers that still apply,
never invent facts, numbers, quotes or citations. Do not add information not in the passage or the evidence."""
    user_msg = f"Extra instruction: {body.instruction or 'none'}\n\nEVIDENCE:\n{evidence[:9000]}\n\nPASSAGE:\n{body.selection}"
    try:
        suggestion = (await d.llm.text(system=system, user=user_msg, agent="edit_assistant")).strip()
    except LLMAuthError as e:
        raise Conflict("LLM credentials are missing or invalid. Configure them in Settings.", code="llm_auth") from e
    except LLMError as e:
        raise Conflict(f"The AI provider failed: {str(e)[:200]}", code="llm_unavailable", status_code=502) from e
    rep = check_article(suggestion, texts)
    warnings = ([f"Citation keys not in your sources: {rep.invalid_citations}"] if rep.invalid_citations else []) + \
              ([f"Figures not found in sources: {rep.unsupported_numbers}"] if rep.unsupported_numbers else []) + \
              ([f"Quotations not found in sources: {rep.unverifiable_quotes}"] if rep.unverifiable_quotes else [])
    return {"original": body.selection, "suggestion": suggestion, "warnings": warnings, "applied": False}


@router.post("/content/review")
async def review(project: OwnedProject, db: DB, user: CurrentUser, request: Request):
    """Re-runs deterministic integrity checks + the editorial agent on the CURRENT text."""
    ga = await _article(db, project.id)
    d = await make_deps(request, user.id, project.id)
    evidence, texts, _ = await _evidence(d, project.id)
    rep = check_article(ga.body_markdown, texts)
    notes = [f"{k}: {v}" for k, v in (("invalid_citations", rep.invalid_citations), ("unverifiable_quotes", rep.unverifiable_quotes),
                                       ("unsupported_numbers", rep.unsupported_numbers), ("close_copy", rep.overlapping_paragraphs)) if v]
    from app.models import BlogTopic
    t = (await db.execute(select(BlogTopic).where(BlogTopic.project_id == project.id))).scalar_one()
    try:
        ed = await review_article(d.llm, title=ga.title, body=ga.body_markdown, evidence=evidence, audience=t.audience, style=t.style,
                                  word_target=t.word_count_target, word_count=ga.word_count, integrity_notes=notes)
    except LLMAuthError as e:
        raise Conflict("LLM credentials are missing or invalid. Configure them in Settings.", code="llm_auth") from e
    except LLMError as e:
        raise Conflict(f"The AI provider failed: {str(e)[:200]}", code="llm_unavailable", status_code=502) from e
    ga.editorial_review = {**ed.model_dump(), "integrity_notes": notes}
    ga.originality_report = rep.to_dict()
    ga.validation_report = await build_validation_report(db, project.id)
    return {"editorial_review": ga.editorial_review, "originality_report": ga.originality_report, "validation_report": ga.validation_report}


@router.get("/preview")
async def preview(project: OwnedProject, db: DB):
    r, ga, seo = await render_project(db, project.id)
    return {"title": ga.title, "html": r.html, "toc": r.toc, "reading_minutes": r.reading_minutes, "word_count": r.word_count,
            "references": [x.__dict__ for x in r.references], "seo": {"title": seo.seo_title, "description": seo.meta_description} if seo else None}


@router.get("/export")
async def export(project: OwnedProject, db: DB, format: Literal["md", "html", "pdf"] = "md"):
    r, ga, seo = await render_project(db, project.id)
    safe = (seo.slug if seo and seo.slug else "blog")
    if format == "md":
        srcs = await load_sources(db, project.id)
        _, id_to_key = key_maps(srcs)
        from app.models import ArticleCitation
        cites = (await db.execute(select(ArticleCitation).where(ArticleCitation.article_id == ga.id))).scalars().all()
        k2n = {id_to_key[c.source_id]: c.number for c in cites if c.source_id in id_to_key}
        return Response(to_markdown_export(ga, r.references, k2n), media_type="text/markdown",
                        headers={"Content-Disposition": f'attachment; filename="{safe}.md"'})
    doc = (f'<!doctype html><html><head><meta charset="utf-8"><title>{_esc(ga.title)}</title>'
           '<style>body{font:16px/1.65 Georgia,serif;max-width:720px;margin:2rem auto;padding:0 1rem}img{max-width:100%}'
           'table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:4px 8px}</style></head><body>'
           f"<h1>{_esc(ga.title)}</h1>{r.html}</body></html>")
    if format == "html":
        return Response(doc, media_type="text/html", headers={"Content-Disposition": f'attachment; filename="{safe}.html"'})
    try:
        from weasyprint import HTML
        pdf = HTML(string=doc.replace('src="/api/v1/media/', 'src="about:blank#')).write_pdf()
    except Exception as e:  # noqa: BLE001 - weasyprint needs native pango libs
        raise Conflict(f"PDF export is unavailable on this server (missing system libraries: {type(e).__name__}). "
                       "Install pango (see docs/deployment.md) or export HTML/Markdown.", code="pdf_unavailable", status_code=501) from e
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{safe}.pdf"'})


def _esc(s: str) -> str:
    import html
    return html.escape(s)




class FixIssueIn(BaseModel):
    index: int = Field(ge=0, description="Index into editorial_review.issues")


@router.post("/content/fix-issue")
async def fix_issue(body: FixIssueIn, project: OwnedProject, db: DB, user: CurrentUser, request: Request):
    """Ask the writer to fix ONE editorial issue. Returns a whole-article suggestion; nothing is saved until the
    user accepts it (PUT /content with origin=ai_edit_accepted)."""
    from app.agents.schemas import ArticleOut, EditorialIssue, FaqItem
    from app.agents.writing.agent import revise_article
    from app.models import BlogTopic
    ga = await _article(db, project.id)
    issues = (ga.editorial_review or {}).get("issues", [])
    if body.index >= len(issues):
        raise NotFound("No such editorial issue")
    t = (await db.execute(select(BlogTopic).where(BlogTopic.project_id == project.id))).scalar_one()
    d = await make_deps(request, user.id, project.id)
    evidence, texts, _ = await _evidence(d, project.id)
    art = ArticleOut(title=ga.title, body_markdown=ga.body_markdown, summary=ga.summary, faq=[FaqItem(**f) for f in ga.faq],
                     social_description=ga.social_description)
    try:
        revised = await revise_article(d.llm, article=art, issues=[EditorialIssue(**issues[body.index])], evidence=evidence,
                                       style=t.style, language=t.language, integrity_notes=[])
    except LLMAuthError as e:
        raise Conflict(f"LLM credentials problem: {e}. Configure them in Settings.", code="llm_auth") from e
    except LLMError as e:
        raise Conflict(f"The AI provider failed: {str(e)[:200]}", code="llm_unavailable", status_code=502) from e
    rep = check_article(revised.body_markdown, texts)
    warnings = ([f"Citation keys not in your sources: {rep.invalid_citations}"] if rep.invalid_citations else []) + \
               ([f"Figures not found in sources: {rep.unsupported_numbers}"] if rep.unsupported_numbers else []) + \
               ([f"Quotations not found in sources: {rep.unverifiable_quotes}"] if rep.unverifiable_quotes else [])
    return {"original": ga.body_markdown, "suggestion": revised.body_markdown, "warnings": warnings, "applied": False,
            "issue": issues[body.index], "base_version": ga.current_version}
