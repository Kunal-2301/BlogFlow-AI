"""Deterministic integrity checks. These do not trust the LLM: they test claims against stored source text."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_WS = re.compile(r"\s+")
_CITE = re.compile(r"\[(S\d+)\]")
_QUOTE = re.compile(r"[\"“]([^\"”]{25,400})[\"”]")
_NUM = re.compile(
    r"\$\s?\d[\d,.]*\s?(?:million|billion|trillion)?|"
    r"\b\d[\d,]*(?:\.\d+)?\s?(?:%|(?:percent|times|million|billion|trillion)\b)", re.I)


def norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    return _WS.sub(" ", re.sub(r"[^\w\s'%$.-]", " ", s)).strip()


def quote_in_text(quote: str, text: str) -> bool:
    """True when the quote appears verbatim (after normalisation). A quote elided with '...' must have every
    fragment present, in order, and at least one substantial fragment, so ellipses cannot stitch unrelated text."""
    t = norm(text)
    frags = [norm(f) for f in re.split(r"\.\.\.|…|\[…\]|\[\.\.\.\]", quote) if norm(f)]
    if not frags or max(len(f) for f in frags) < 15:
        return False
    pos = 0
    for f in frags:
        i = t.find(f, pos)
        if i < 0:
            return False
        pos = i + len(f)
    return True


def citations_in(markdown: str) -> list[str]:
    return _CITE.findall(markdown)


@dataclass
class IntegrityReport:
    invalid_citations: list[str] = field(default_factory=list)
    uncited_paragraphs: int = 0
    unverifiable_quotes: list[str] = field(default_factory=list)
    unsupported_numbers: list[str] = field(default_factory=list)
    max_overlap: float = 0.0
    overlapping_paragraphs: list[dict] = field(default_factory=list)
    distinct_sources_cited: int = 0

    @property
    def blocking(self) -> bool:
        return bool(self.invalid_citations or self.unverifiable_quotes or self.overlapping_paragraphs)

    def to_dict(self) -> dict:
        return {**self.__dict__, "blocking": self.blocking}


def _shingles(text: str, n: int = 8) -> set[tuple[str, ...]]:
    w = norm(text).split()
    return {tuple(w[i:i + n]) for i in range(max(0, len(w) - n + 1))}


def check_article(markdown: str, sources: dict[str, str], *, overlap_threshold: float = 0.25) -> IntegrityReport:
    """sources: {source_key: extracted_text} for USABLE sources only."""
    rep = IntegrityReport()
    cited = set(citations_in(markdown))
    rep.invalid_citations = sorted(c for c in cited if c not in sources)
    rep.distinct_sources_cited = len(cited & set(sources))
    corpus = " ".join(sources.values())
    ncorpus = norm(corpus)
    src_shingles = {k: _shingles(v) for k, v in sources.items()}
    for para in [p.strip() for p in markdown.split("\n\n") if p.strip()]:
        if para.startswith(("#", "|", "```", "-", "*", ">")) or len(para.split()) < 25:
            pass
        elif not _CITE.search(para) and para.count(".") >= 2:
            rep.uncited_paragraphs += 1
        # Quotations must literally exist in a source.
        for q in _QUOTE.findall(para):
            if norm(q) not in ncorpus:
                rep.unverifiable_quotes.append(q[:120])
        # Close-copy detection via 8-gram shingle overlap.
        ps = _shingles(para)
        if ps:
            best = max((len(ps & s) / len(ps) for s in src_shingles.values()), default=0.0)
            rep.max_overlap = max(rep.max_overlap, best)
            if best >= overlap_threshold:
                rep.overlapping_paragraphs.append({"excerpt": para[:100], "overlap": round(best, 2)})
    # Numbers/percentages in the article must appear somewhere in the sources.
    for m in {m.group(0).strip() for m in _NUM.finditer(markdown)}:
        if norm(m) not in ncorpus and m.replace(" ", "") not in corpus.replace(" ", ""):
            rep.unsupported_numbers.append(m)
    return rep
