# Evaluation

Only metrics that are **computed from stored data** are shown (`GET /api/v1/analytics/evaluation/{blog_id}`, module `backend/app/evaluation/`).
A metric that cannot be computed is omitted rather than defaulted.

| Area | Computed metrics |
|---|---|
| Research | search success rate, queries yielding results, source count, unique domains, diversity, top-domain share, usable-source rate, extraction success rate, dated/verified-date rate, median source age, high-confidence share |
| Factual | claim support rate, conflicting / unverified claims, citation validity, unsupported figures, unverifiable quotes, max source overlap, uncited substantive paragraphs |
| Writing | words, vs target, Flesch reading ease (English), 4-gram repetition ratio, heading structure (skips/duplicates) |
| SEO | deterministic checklist pass count |
| Agents | task completion rate, failure rate, retries, tokens, estimated cost, workflow seconds |

## Reproducible dataset
`evaluation/datasets/integrity_cases.json`: hand-written sources + articles with **known defects** (fabricated quote and
figure, invented citation, close copy) and a clean control. `scripts/run_evaluation.py` (offline, no keys) and
`tests/test_trends_eval.py` assert every expected detection. CI runs it.

## Not included (honest scope)
* **Ragas / DeepEval** are *not installed or run*: they need an LLM judge and API spend. The module is structured so an
  LLM-judged faithfulness metric can be added behind an opt-in flag; no such scores are fabricated or displayed.
* **LangSmith**: set `BLOGFLOW_LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY`; runs carry `project_id/user_id/job_id`
  metadata. Not exercised here (no key).
