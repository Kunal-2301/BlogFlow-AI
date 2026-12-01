from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.agents.image.agent import plan_cover_image
from app.agents.seo.agent import generate_seo, seo_checklist
from app.api.deps import DB, CurrentUser, OwnedProject
from app.api.deps_llm import make_deps
from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound
from app.graph.store import is_usable, key_maps, load_sources
from app.models import BlogTopic, GeneratedArticle, GeneratedImage, SeoMetadata
from app.providers.image import ImageError
from app.providers.llm import LLMAuthError, LLMError

router = APIRouter(tags=["seo", "images"])
SEO_FIELDS = ("seo_title", "meta_description", "slug", "primary_keyword", "secondary_keywords", "related_keywords", "tags", "category",
              "internal_link_suggestions", "external_link_suggestions", "og_title", "og_description", "image_alt")


class SeoIn(BaseModel):
    seo_title: str | None = Field(default=None, max_length=200)
    meta_description: str | None = Field(default=None, max_length=400)
    slug: str | None = Field(default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)
    primary_keyword: str | None = Field(default=None, max_length=200)
    secondary_keywords: list[str] | None = None
    related_keywords: list[str] | None = None
    tags: list[str] | None = None
    category: str | None = Field(default=None, max_length=80)
    internal_link_suggestions: list[str] | None = None
    og_title: str | None = Field(default=None, max_length=200)
    og_description: str | None = Field(default=None, max_length=400)
    image_alt: str | None = Field(default=None, max_length=300)


async def _seo(db, pid) -> SeoMetadata:
    s = (await db.execute(select(SeoMetadata).where(SeoMetadata.project_id == pid))).scalar_one_or_none()
    if not s:
        raise NotFound("No SEO metadata yet")
    return s


async def _recheck(db, pid: str, seo: SeoMetadata) -> None:
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == pid))).scalar_one()
    t = (await db.execute(select(BlogTopic).where(BlogTopic.project_id == pid))).scalar_one()
    img = (await db.execute(select(GeneratedImage).where(GeneratedImage.project_id == pid, GeneratedImage.is_selected))).scalars().first()
    seo.checklist = seo_checklist(title=ga.title, body=ga.body_markdown, seo_title=seo.seo_title, meta=seo.meta_description, slug=seo.slug,
                                  primary=seo.primary_keyword, has_image=bool(img), image_alt=seo.image_alt or (img.alt_text if img else ""),
                                  word_count=ga.word_count, word_target=t.word_count_target, internal_suggestions=len(seo.internal_link_suggestions or []))


def _seo_out(s: SeoMetadata) -> dict:
    return {**{k: getattr(s, k) for k in SEO_FIELDS}, "checklist": s.checklist,
            "note": "No search-volume, difficulty or ranking data is shown: none is available from the configured providers."}


@router.get("/blogs/{blog_id}/seo")
async def get_seo(project: OwnedProject, db: DB):
    s = await _seo(db, project.id)
    await _recheck(db, project.id, s)
    return _seo_out(s)


@router.put("/blogs/{blog_id}/seo")
async def put_seo(body: SeoIn, project: OwnedProject, db: DB):
    s = (await db.execute(select(SeoMetadata).where(SeoMetadata.project_id == project.id))).scalar_one_or_none()
    if s is None:
        s = SeoMetadata(project_id=project.id)
        db.add(s)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(s, k, v)
    if body.category:
        project.category = body.category
    await db.flush()
    await _recheck(db, project.id, s)
    return _seo_out(s)


@router.post("/blogs/{blog_id}/seo/generate")
async def gen_seo(project: OwnedProject, db: DB, user: CurrentUser, request: Request):
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == project.id))).scalar_one_or_none()
    if not ga:
        raise NotFound("Generate the article first")
    t = (await db.execute(select(BlogTopic).where(BlogTopic.project_id == project.id))).scalar_one()
    srcs = await load_sources(db, project.id)
    _, id_to_key = key_maps(srcs)
    keys = [id_to_key[x.id] for x in srcs if is_usable(x)]
    d = await make_deps(request, user.id, project.id)
    try:
        out = await generate_seo(d.llm, title=ga.title, body=ga.body_markdown, topic=t.topic, audience=t.audience, language=t.language,
                                 source_keys=keys, existing_categories=[])
    except LLMAuthError as e:
        raise Conflict("LLM credentials are missing or invalid. Configure them in Settings.", code="llm_auth") from e
    except LLMError as e:
        raise AppError(f"The AI provider failed: {str(e)[:200]}", code="llm_unavailable", status_code=502) from e
    s = (await db.execute(select(SeoMetadata).where(SeoMetadata.project_id == project.id))).scalar_one_or_none() or SeoMetadata(project_id=project.id)
    db.add(s)
    for k, v in out.model_dump().items():
        if k != "external_link_suggestions":
            setattr(s, k, v)
    s.external_link_suggestions = [{"source_key": k, "url": next((x.url for x in srcs if id_to_key[x.id] == k), None)} for k in out.external_link_suggestions]
    await db.flush()
    await _recheck(db, project.id, s)
    return _seo_out(s)


# ───────── images ─────────
def _img(i: GeneratedImage) -> dict:
    return {"id": i.id, "origin": i.origin, "prompt": i.prompt, "provider": i.provider, "alt_text": i.alt_text,
            "is_selected": i.is_selected, "url": f"/api/v1/media/{i.id}", "created_at": i.created_at}


@router.get("/blogs/{blog_id}/images")
async def list_images(project: OwnedProject, db: DB):
    rows = (await db.execute(select(GeneratedImage).where(GeneratedImage.project_id == project.id).order_by(GeneratedImage.created_at.desc()))).scalars().all()
    return {"items": [_img(i) for i in rows]}


class ImageGenIn(BaseModel):
    feedback: str | None = Field(default=None, max_length=500)
    prompt: str | None = Field(default=None, max_length=3000, description="Use this exact prompt instead of an LLM-written one")


@router.post("/blogs/{blog_id}/images/generate", status_code=201)
async def gen_image(body: ImageGenIn, project: OwnedProject, db: DB, user: CurrentUser, request: Request):
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == project.id))).scalar_one_or_none()
    if not ga:
        raise NotFound("Generate the article first")
    d = await make_deps(request, user.id, project.id)
    if d.image is None:
        raise Conflict("No image provider is configured. Add an API key in Settings, or upload your own image.", code="image_provider_missing")
    try:
        if body.prompt:
            prompt, alt = body.prompt, ga.title
        else:
            plan = await plan_cover_image(d.llm, title=ga.title, summary=ga.summary, feedback=body.feedback)
            prompt, alt = plan.prompt, plan.alt_text
        res = await d.image.generate(prompt)
    except (ImageError, LLMError) as e:
        raise AppError(f"Image generation failed: {str(e)[:200]}", code="image_failed", status_code=502) from e
    folder = Path(get_settings().media_dir) / project.id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}.png"
    path.write_bytes(res.data)
    await db.execute(update(GeneratedImage).where(GeneratedImage.project_id == project.id).values(is_selected=False))
    img = GeneratedImage(project_id=project.id, origin="generated", prompt=prompt, provider=res.provider, file_path=str(path),
                         mime_type=res.mime, alt_text=alt, is_selected=True)
    db.add(img)
    await d.record_usage(project.id, "image", res.provider, 1, "cover_image")
    await db.flush()
    return _img(img)


class SelectIn(BaseModel):
    image_id: str
    alt_text: str | None = Field(default=None, max_length=300)


@router.post("/blogs/{blog_id}/images/select")
async def select_image(body: SelectIn, project: OwnedProject, db: DB):
    img = await db.get(GeneratedImage, body.image_id)
    if not img or img.project_id != project.id:
        raise NotFound("Image not found")
    await db.execute(update(GeneratedImage).where(GeneratedImage.project_id == project.id).values(is_selected=False))
    img.is_selected = True
    if body.alt_text is not None:
        img.alt_text = body.alt_text
    await db.flush()
    return _img(img)


_MAGIC = {b"\x89PNG\r\n\x1a\n": ("image/png", ".png"), b"\xff\xd8\xff": ("image/jpeg", ".jpg"), b"RIFF": ("image/webp", ".webp")}


@router.post("/blogs/{blog_id}/images/upload", status_code=201)
async def upload_image(project: OwnedProject, db: DB, file: UploadFile = File(...), alt_text: str = ""):
    data = await file.read(5_000_001)
    if len(data) > 5_000_000:
        raise AppError("Image too large (max 5 MB)", code="too_large", status_code=413)
    kind = next((v for k, v in _MAGIC.items() if data.startswith(k)), None)  # sniff bytes, never trust the client's type
    if not kind or (kind[0] == "image/webp" and data[8:12] != b"WEBP"):
        raise AppError("Only PNG, JPEG or WebP images are accepted", code="unsupported_media", status_code=415)
    folder = Path(get_settings().media_dir) / project.id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}{kind[1]}"
    path.write_bytes(data)
    await db.execute(update(GeneratedImage).where(GeneratedImage.project_id == project.id).values(is_selected=False))
    img = GeneratedImage(project_id=project.id, origin="uploaded", file_path=str(path), mime_type=kind[0], alt_text=alt_text[:300], is_selected=True)
    db.add(img)
    await db.flush()
    return _img(img)


@router.get("/media/{image_id}")
async def media(image_id: str, db: DB):
    """Cover images are served by unguessable id so <img> tags and published pages can load them."""
    img = await db.get(GeneratedImage, image_id)
    if not img or not Path(img.file_path).exists():
        raise NotFound("Image not found")
    return FileResponse(img.file_path, media_type=img.mime_type, headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})


