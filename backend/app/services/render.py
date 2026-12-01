"""Markdown -> sanitised HTML with numbered citations and a generated references list."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

import nh3
from markdown_it import MarkdownIt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.graph.store import key_maps, load_sources
from app.models import (
    ArticleCitation,
    GeneratedArticle,
    GeneratedImage,
    ResearchSource,
    SeoMetadata,
)

_md = MarkdownIt("commonmark", {"html": False}).enable("table")
_CITE = re.compile(r"\[(S\d+)\]")
ALLOWED_TAGS = {"p", "h1", "h2", "h3", "h4", "ul", "ol", "li", "strong", "em", "blockquote", "code", "pre", "a", "table",
                "thead", "tbody", "tr", "th", "td", "sup", "br", "hr", "img", "figure", "figcaption", "section", "nav"}
ALLOWED_ATTRS = {"a": {"href", "title", "id"}, "img": {"src", "alt"}, "sup": {"id"}, "h2": {"id"}, "h3": {"id"},
                 "li": {"id"}, "section": {"id", "class"}, "nav": {"class"}}


@dataclass
class Reference:
    number: int
    title: str
    publisher: str | None
    url: str
    published: str | None
    date_status: str


@dataclass
class Rendered:
    title: str
    html: str
    toc: list[dict]
    references: list[Reference]
    word_count: int
    reading_minutes: int
    cited_markdown: str = ""  # body with [n] citations + References (no H1), for Markdown destinations


def slug_id(s: str) -> str:
    return re.sub(r"[^\w-]+", "-", s.lower()).strip("-")[:60]


def number_citations(markdown: str, key_to_number: dict[str, int]) -> str:
    def sub(m: re.Match) -> str:
        n = key_to_number.get(m.group(1))
        return f"[[{n}]](#ref-{n})" if n else ""  # unknown keys are dropped, never rendered as fake refs
    return _CITE.sub(sub, markdown)


def render_markdown(markdown: str, title: str, key_to_number: dict[str, int], refs: list[Reference],
                    cover_url: str | None = None, cover_alt: str = "") -> Rendered:
    body_html = _md.render(number_citations(markdown, key_to_number))
    body_html = re.sub(r"<h([23])>(.*?)</h\1>", lambda m: f'<h{m.group(1)} id="{slug_id(re.sub("<[^>]+>", "", m.group(2)))}">{m.group(2)}</h{m.group(1)}>',
                       body_html)
    toc = [{"level": int(m.group(1)), "id": m.group(2), "text": re.sub("<[^>]+>", "", m.group(3))}
           for m in re.finditer(r'<h([23]) id="([^"]+)">(.*?)</h\1>', body_html)]
    parts = []
    if cover_url:
        parts.append(f'<figure><img src="{html.escape(cover_url)}" alt="{html.escape(cover_alt)}"></figure>')
    parts.append(body_html)
    if refs:
        items = "".join(
            f'<li id="ref-{r.number}">{html.escape(r.publisher + " — " if r.publisher else "")}'
            f'<a href="{html.escape(r.url)}">{html.escape(r.title)}</a>'
            f'{html.escape(f" ({r.published})") if r.published else " (publication date unknown)"}</li>' for r in refs)
        parts.append(f'<section class="references"><h2 id="references">References</h2><ol>{items}</ol></section>')
    clean = nh3.clean("".join(parts), tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRS, url_schemes={"http", "https"},
                      link_rel="noopener noreferrer nofollow")
    words = len(re.findall(r"\b[\w'’-]+\b", markdown))
    return Rendered(title, clean, toc, refs, words, max(1, round(words / 220)))


async def render_project(db: AsyncSession, project_id: str, *, media_base: str = "/api/v1/media") -> tuple[Rendered, GeneratedArticle, SeoMetadata | None]:
    ga = (await db.execute(select(GeneratedArticle).where(GeneratedArticle.project_id == project_id))).scalar_one()
    seo = (await db.execute(select(SeoMetadata).where(SeoMetadata.project_id == project_id))).scalar_one_or_none()
    img = (await db.execute(select(GeneratedImage).where(GeneratedImage.project_id == project_id,
                                                         GeneratedImage.is_selected))).scalars().first()
    cites = (await db.execute(select(ArticleCitation).where(ArticleCitation.article_id == ga.id)
                              .order_by(ArticleCitation.number))).scalars().all()
    srcs = {s.id: s for s in await load_sources(db, project_id)}
    _, id_to_key = key_maps(list(srcs.values()))
    key_to_num = {id_to_key[c.source_id]: c.number for c in cites if c.source_id in id_to_key}
    refs = []
    for c in cites:
        s: ResearchSource | None = srcs.get(c.source_id)
        if s:
            refs.append(Reference(c.number, s.title or s.url, s.publisher or s.domain, s.url,
                                  s.published_at.date().isoformat() if s.published_at else None, s.date_status))
    r = render_markdown(ga.body_markdown, ga.title, key_to_num, refs, f"{media_base}/{img.id}" if img else None,
                        img.alt_text if img else "")
    r.cited_markdown = markdown_body(ga, refs, key_to_num)
    return r, ga, seo


def to_markdown_export(ga: GeneratedArticle, refs: list[Reference], key_to_num: dict[str, int]) -> str:
    return f"# {ga.title}\n\n" + markdown_body(ga, refs, key_to_num)


def markdown_body(ga: GeneratedArticle, refs: list[Reference], key_to_num: dict[str, int]) -> str:
    """Article body with numbered [n] citations and a References list, without the H1 title."""
    body = _CITE.sub(lambda m: f"[{key_to_num[m.group(1)]}]" if m.group(1) in key_to_num else "", ga.body_markdown)
    lines = [body.strip(), ""]
    if refs:
        lines += ["## References", ""] + [f"{r.number}. {r.publisher + ' — ' if r.publisher else ''}[{r.title}]({r.url})"
                                           + (f" ({r.published})" if r.published else " (publication date unknown)") for r in refs]
    return "\n".join(lines) + "\n"


