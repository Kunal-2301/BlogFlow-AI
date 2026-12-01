"""Content parsers: HTML (trafilatura), RSS/Atom (feedparser), PDF (pypdf). No scripts are ever executed."""
from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime

import feedparser
import trafilatura
from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.search.base import parse_date

MAX_TEXT_CHARS = 60_000
_STAT_RX = re.compile(r"[^.!?\n]*\b\d[\d,.]*\s?(%|percent|million|billion|trillion|x\b|times|users|developers|"
                      r"companies|dollars|\$)[^.!?\n]*[.!?]?", re.I)


@dataclass
class ParsedDocument:
    text: str = ""
    title: str | None = None
    headings: list[str] = field(default_factory=list)
    published_at: datetime | None = None
    updated_at: datetime | None = None
    publisher: str | None = None
    author: str | None = None
    canonical_url: str | None = None
    date_origin: str = "unknown"  # structured_metadata | feed | pdf_metadata | unknown
    statistics: list[str] = field(default_factory=list)


def extract_statistics(text: str, limit: int = 12) -> list[str]:
    seen, out = set(), []
    for m in _STAT_RX.finditer(text):
        s = " ".join(m.group(0).split())
        if 20 < len(s) < 300 and s not in seen:
            seen.add(s)
            out.append(s)
        if len(out) >= limit:
            break
    return out


def _jsonld_dates(soup: BeautifulSoup) -> tuple[str | None, str | None, str | None]:
    pub = mod = publisher = None
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (ValueError, TypeError):
            continue
        for node in data if isinstance(data, list) else [data]:
            for n in node.get("@graph", [node]) if isinstance(node, dict) else []:
                if not isinstance(n, dict):
                    continue
                pub = pub or n.get("datePublished")
                mod = mod or n.get("dateModified")
                p = n.get("publisher")
                if isinstance(p, dict):
                    publisher = publisher or p.get("name")
    return pub, mod, publisher


def parse_html(html: str, url: str) -> ParsedDocument:
    soup = BeautifulSoup(html, "lxml")
    doc = ParsedDocument()
    # Only *explicit structured metadata* counts as a verified date; we never guess from body text.
    pub, mod, publisher = _jsonld_dates(soup)
    for key in ("article:published_time", "og:article:published_time", "datePublished", "date", "pubdate"):
        m = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
        if m and m.get("content") and not pub:
            pub = m["content"]
    for key in ("article:modified_time", "og:updated_time", "dateModified"):
        m = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
        if m and m.get("content") and not mod:
            mod = m["content"]
    if not pub:
        t = soup.find("time", attrs={"datetime": True, "itemprop": "datePublished"})
        pub = t["datetime"] if t else None
    doc.published_at, doc.updated_at = parse_date(pub), parse_date(mod)
    if doc.published_at:
        doc.date_origin = "structured_metadata"
    og_site = soup.find("meta", attrs={"property": "og:site_name"})
    doc.publisher = publisher or (og_site["content"] if og_site and og_site.get("content") else None)
    can = soup.find("link", rel="canonical")
    doc.canonical_url = can["href"] if can and can.get("href") else None
    doc.title = (soup.find("meta", attrs={"property": "og:title"}) or {}).get("content") or (
        soup.title.string.strip() if soup.title and soup.title.string else None)
    author = soup.find("meta", attrs={"name": "author"})
    doc.author = author["content"] if author and author.get("content") else None
    text = trafilatura.extract(html, url=url, include_comments=False, include_tables=True,
                               favor_precision=True, output_format="txt") or ""
    doc.text = text[:MAX_TEXT_CHARS]
    doc.headings = [h.get_text(" ", strip=True) for h in soup.find_all(["h1", "h2", "h3"])][:40]
    doc.statistics = extract_statistics(doc.text)
    return doc


def parse_pdf(data: bytes) -> ParsedDocument:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("Encrypted PDF")
    pages = [(p.extract_text() or "") for p in reader.pages[:40]]
    doc = ParsedDocument(text="\n".join(pages)[:MAX_TEXT_CHARS])
    meta = reader.metadata
    if meta:
        doc.title = meta.title
        raw = (meta.get("/CreationDate") or "")[2:10] if meta.get("/CreationDate") else ""
        if raw and len(raw) == 8:
            doc.published_at = parse_date(f"{raw[:4]}-{raw[4:6]}-{raw[6:]}")
            doc.date_origin = "pdf_metadata" if doc.published_at else "unknown"
    doc.statistics = extract_statistics(doc.text)
    return doc


def parse_feed(xml: str) -> ParsedDocument:
    feed = feedparser.parse(xml)
    lines = []
    newest = None
    for e in feed.entries[:30]:
        d = parse_date(e.get("published") or e.get("updated"))
        newest = max(filter(None, [newest, d]), default=None)
        summary = BeautifulSoup(e.get("summary", ""), "lxml").get_text(" ", strip=True)[:400]
        lines.append(f"{e.get('title', '')} ({d.date() if d else 'date unknown'}): {summary}")
    doc = ParsedDocument(text="\n".join(lines), title=feed.feed.get("title"), publisher=feed.feed.get("title"))
    doc.published_at, doc.date_origin = newest, ("feed" if newest else "unknown")
    return doc


def parse_by_type(content_type: str, body: bytes, url: str) -> ParsedDocument:
    if content_type == "application/pdf":
        return parse_pdf(body)
    text = body.decode("utf-8", "replace")
    if content_type in ("application/rss+xml", "application/atom+xml", "application/xml", "text/xml"):
        return parse_feed(text)
    if content_type == "text/plain":
        return ParsedDocument(text=text[:MAX_TEXT_CHARS])
    return parse_html(text, url)
