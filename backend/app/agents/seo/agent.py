from __future__ import annotations

import re
from dataclasses import dataclass

from app.agents.common import BASE_RULES
from app.agents.schemas import SeoOut
from app.providers.llm import LLMClient


def slugify(s: str) -> str:
    s = re.sub(r"[^\w\s-]", "", s.lower(), flags=re.UNICODE)
    return re.sub(r"[\s_-]+", "-", s).strip("-")[:80]


async def generate_seo(llm: LLMClient, *, title: str, body: str, topic: str, audience: str, language: str,
                       source_keys: list[str], existing_categories: list[str]) -> SeoOut:
    system = BASE_RULES + f"""
ROLE: SEO Optimization agent. Optimise for humans first; no keyword stuffing.
Produce: SEO title (<=60 chars), meta description (120-160 chars, accurate, no clickbait), URL slug, one
primary keyword (a natural phrase that appears in the article), secondary and related keywords, tags,
a category (reuse one of: {', '.join(existing_categories) or 'none yet'} if it fits), Open Graph title/description,
image alt text, internal-link TOPIC suggestions (no invented URLs) and external references as source keys from:
{', '.join(source_keys)}. Do NOT state search volume, difficulty, or ranking predictions: you have no such data.
Language: {language}."""
    user = f"Topic: {topic}\nAudience: {audience}\nTitle: {title}\n\nArticle:\n{body[:9000]}"
    seo = await llm.structured(SeoOut, system=system, user=user, agent="seo")
    seo.slug = slugify(seo.slug or seo.seo_title)
    seo.external_link_suggestions = [k for k in seo.external_link_suggestions if k in source_keys]
    return seo


@dataclass
class Check:
    id: str
    label: str
    passed: bool
    detail: str


def seo_checklist(*, title: str, body: str, seo_title: str, meta: str, slug: str, primary: str,
                  has_image: bool, image_alt: str, word_count: int, word_target: int,
                  internal_suggestions: int) -> list[dict]:
    """Transparent, deterministic checks. No predictions, no fabricated metrics."""
    first_para = next((p for p in body.split("\n\n") if p.strip() and not p.startswith("#")), "")
    h2s = re.findall(r"^##\s+(.+)$", body, re.M)
    levels = [len(m.group(1)) for m in re.finditer(r"^(#{1,6})\s", body, re.M)]
    skips = any(b - a > 1 for a, b in zip(levels, levels[1:], strict=False))
    pk = primary.lower().strip()
    density = (body.lower().count(pk) * max(1, len(pk.split())) / max(1, word_count)) if pk else 0
    checks = [
        Check("title_len", "SEO title is 30-60 characters", 30 <= len(seo_title) <= 60, f"{len(seo_title)} chars"),
        Check("meta_len", "Meta description is 120-160 characters", 120 <= len(meta) <= 160, f"{len(meta)} chars"),
        Check("slug", "Slug is lowercase, hyphenated, <=75 chars", bool(re.fullmatch(r"[\w-]{3,75}", slug)) and slug == slug.lower(), slug),
        Check("kw_title", "Primary keyword appears in SEO title", bool(pk) and pk in seo_title.lower(), primary),
        Check("kw_intro", "Primary keyword appears in the first paragraph", bool(pk) and pk in first_para.lower(), ""),
        Check("kw_meta", "Primary keyword appears in meta description", bool(pk) and pk in meta.lower(), ""),
        Check("kw_density", "Keyword density is natural (<3%)", density < 0.03, f"{density:.1%}"),
        Check("h2_count", "Article has at least 3 H2 sections", len(h2s) >= 3, f"{len(h2s)} H2"),
        Check("heading_hier", "Heading levels do not skip", not skips, ""),
        Check("length", "Length is within 25% of target", abs(word_count - word_target) <= 0.25 * word_target,
              f"{word_count} vs ~{word_target}"),
        Check("image", "Cover image present", has_image, ""),
        Check("alt", "Image alt text present", bool(image_alt) or not has_image, image_alt[:60]),
        Check("internal", "Internal link topics suggested", internal_suggestions > 0, f"{internal_suggestions}"),
    ]
    return [c.__dict__ for c in checks]
