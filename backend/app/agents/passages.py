"""Relevant-passage selection. Agents get the parts of a page that matter for the topic/claim instead of only the
first N characters. Deterministic BM25-style lexical scoring: cheap, explainable, no embeddings or API calls."""
from __future__ import annotations

import math
import re
from collections import Counter

_STOP = set("""a an and are as at be been but by can could did do does for from had has have how if in into is it its may
more most not of on or our so such than that the their them then there these they this to was we were what when which while
who will with would you your about also new using use used one two""".split())
_TOK = re.compile(r"[a-z0-9][a-z0-9'+.-]*")
GAP = "\n[…]\n"


def _terms(text: str) -> list[str]:
    return [t.strip(".'") for t in _TOK.findall(text.lower()) if t not in _STOP and len(t) > 2]


def chunk(text: str, size: int = 700) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=[A-Z#*-])", text) if p.strip()]
    out: list[str] = []
    buf = ""
    for p in paras:
        if len(p) > size * 1.5:  # long paragraph: split on sentences
            for s in re.split(r"(?<=[.!?])\s+", p):
                if len(buf) + len(s) > size and buf:
                    out.append(buf.strip())
                    buf = ""
                buf += s + " "
            continue
        if len(buf) + len(p) > size and buf:
            out.append(buf.strip())
            buf = ""
        buf += p + "\n"
    if buf.strip():
        out.append(buf.strip())
    return out


def select_passages(text: str, queries: list[str], budget: int = 3500, lede: int = 500) -> str:
    """Lede + highest-scoring chunks for `queries`, kept in document order, within `budget` characters."""
    if len(text) <= budget:
        return text
    chunks = chunk(text)
    if not chunks:
        return text[:budget]
    q = Counter(t for qq in queries for t in _terms(qq))
    df = Counter(t for c in chunks for t in set(_terms(c)))
    n = len(chunks)

    def score(c: str) -> float:
        tf = Counter(_terms(c))
        length = max(1, sum(tf.values()))
        return sum(qw * (tf[t] * 2.2 / (tf[t] + 1.2 * (0.25 + 0.75 * length / 90))) * math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                   for t, qw in q.items() if tf[t])

    chosen = {0}
    used = min(len(chunks[0]), lede)
    for i in sorted(range(1, n), key=lambda i: score(chunks[i]), reverse=True):
        if score(chunks[i]) <= 0 or used + len(chunks[i]) > budget:
            continue
        chosen.add(i)
        used += len(chunks[i]) + len(GAP)
    parts, prev = [], -1
    for i in sorted(chosen):
        piece = chunks[i][:lede] if i == 0 else chunks[i]
        parts.append((GAP if prev >= 0 and i != prev + 1 else ("\n\n" if prev >= 0 else "")) + piece)
        prev = i
    return "".join(parts)
