from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

from app.extraction.fetcher import PoliteFetcher, RobotsDisallowed
from app.extraction.parsers import ParsedDocument, parse_by_type
from app.security.injection import scan_and_neutralise
from app.security.ssrf import FetchError, UnsafeURL


@dataclass
class ExtractionOutcome:
    status: str  # ok | unavailable | blocked_robots | failed | unsupported | unsafe
    detail: str | None = None
    content_type: str | None = None
    final_url: str | None = None
    doc: ParsedDocument | None = None
    text: str = ""
    content_hash: str | None = None
    injection_flags: list[str] | None = None


async def extract_url(url: str, fetcher: PoliteFetcher) -> ExtractionOutcome:
    """Fetch + parse. On any failure the outcome carries NO content: callers must keep metadata only."""
    try:
        res = await fetcher.fetch(url)
    except RobotsDisallowed:
        return ExtractionOutcome("blocked_robots", "Disallowed by robots.txt")
    except UnsafeURL as e:
        return ExtractionOutcome("unsafe", f"Blocked by URL safety policy: {e}")
    except FetchError as e:
        s = str(e)
        return ExtractionOutcome("unsupported" if "Unsupported content" in s else "unavailable", s)
    except Exception as e:  # noqa: BLE001 - one misbehaving page must never abort the whole research stage
        return ExtractionOutcome("failed", f"Unexpected fetch error: {type(e).__name__}")
    try:
        doc = parse_by_type(res.content_type or "text/html", res.body, res.url)
    except Exception as e:  # noqa: BLE001 - parser failures must not kill the run
        return ExtractionOutcome("failed", f"Parse error: {type(e).__name__}", res.content_type, res.url)
    clean, flags = scan_and_neutralise(doc.text)
    if len(clean.strip()) < 200:
        return ExtractionOutcome("unavailable", "No extractable article text (possibly paywalled, "
                                 "login-gated or script-rendered)", res.content_type, res.url, doc)
    doc.text = clean
    h = hashlib.sha256(" ".join(clean.lower().split())[:5000].encode()).hexdigest()
    return ExtractionOutcome("ok", None, res.content_type, res.url, doc, clean, h, flags)


def aware(dt: datetime | None) -> datetime | None:
    return dt
