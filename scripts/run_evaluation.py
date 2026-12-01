#!/usr/bin/env python
"""Reproducible offline evaluation of the integrity guards against evaluation/datasets/integrity_cases.json.

    cd backend && uv run python ../scripts/run_evaluation.py [--out ../evaluation/benchmarks/latest.json]

Exit code is non-zero if any expected detection is missed. No API keys, no network.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.agents.guards import check_article  # noqa: E402
from app.evaluation.metrics import flesch_reading_ease, repetition_ratio  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(ROOT / "evaluation/datasets/integrity_cases.json"))
    ap.add_argument("--out", default=str(ROOT / "evaluation/benchmarks/latest.json"))
    args = ap.parse_args()
    data = json.loads(Path(args.dataset).read_text())
    results, failures = [], 0
    for case in data["cases"]:
        rep = check_article(case["article"], case["sources"])
        got = {"invalid_citations": rep.invalid_citations, "unsupported_numbers": len(rep.unsupported_numbers),
               "unverifiable_quotes": len(rep.unverifiable_quotes), "overlap_blocking": bool(rep.overlapping_paragraphs)}
        ok = got == case["expect"]
        failures += not ok
        results.append({"id": case["id"], "passed": ok, "expected": case["expect"], "got": got,
                        "flesch": flesch_reading_ease(case["article"]), "repetition": repetition_ratio(case["article"])})
        print(f"{'PASS' if ok else 'FAIL'}  {case['id']}" + ("" if ok else f"\n   expected {case['expect']}\n   got      {got}"))
    out = {"dataset": data["name"], "run_at": datetime.now(timezone.utc).isoformat(), "cases": len(results),
           "passed": len(results) - failures, "results": results}
    Path(args.out).write_text(json.dumps(out, indent=2))
    print(f"\n{out['passed']}/{out['cases']} cases passed -> {args.out}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
