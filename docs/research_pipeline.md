# Research pipeline

```
plan → plan_approval* → web_search → extract → assess → synthesize → verify
        verify ─(thin evidence, rounds left)→ web_search   (max 2 rounds by default)
        verify → outline → outline_approval* → write → review
        review ─(blocking issues, cycles left)→ revise → review   (max 2 cycles)
        review → seo → cover_image → validate → READY_FOR_REVIEW
```
`*` human interrupt (LangGraph `interrupt()`); skippable per blog with `auto_approve_plan/outline`.

## Dates
`published_at` + `date_status`: **verified** (explicit page metadata: JSON-LD, `article:published_time`, `<time itemprop>`),
**reported** (search API), **unknown**. Body text is never used to guess a date. `retrieved_at` is stored separately.
Freshness window: sources with a *verified* date outside it are marked unusable; unknown-date sources are kept and labelled.

## Failure handling
| Situation | Behaviour |
|---|---|
| paywall / login / JS-only page | `extraction.status=unavailable`; metadata kept, `confidence=unusable`, never cited |
| robots.txt disallow | `blocked_robots`, not fetched |
| private/metadata/redirect-to-internal URL | `unsafe`, not fetched |
| duplicate/syndicated content (content hash) | `duplicate_of` set, unusable |
| all searches fail / bad key | workflow fails with an actionable message, no retry |
| transient LLM/network error | LLM client retries → fallback model → job-level retry **from the last checkpoint** (max 3 attempts, backoff) |
| zero verifiable claims | workflow fails rather than writing from unsupported claims |
| image provider failure | warning event; workflow continues |

## Durability
Jobs are rows in `jobs` (atomic claim, heartbeat, stale recovery, one active job per blog). The LangGraph checkpoint is
stored in SQLite (dev) or Postgres (prod). Closing the browser never affects a run; `research/retry` resumes after
failure/cancel; cancellation is observed at the next node boundary.

## Re-runs without redoing research (v0.2)
LangGraph forks the existing thread (`update_state(..., as_node=...)`):
| Action | Resumes after | Re-runs |
|---|---|---|
| `POST /research/reanalyze` (after excluding/re-including sources) | `assess` | synthesis → verification → outline → writing → review → SEO → image → validation |
| `POST /outline/regenerate` once an article exists | `verify` | outline (pauses for approval unless auto-approve) → writing → … |
Search and extraction are never repeated; every regenerated article is a new version (nothing is lost).

## Provider robustness (v0.2)
* Errors carry the provider's real reason (`expired_secret_key`, `insufficient_quota`, `model_not_found`).
* Models that only accept their default temperature are detected and retried without it (remembered per model).
* An unavailable model falls through to the fallback models immediately instead of being retried.
* Settings checks an OpenAI/Gemini model name and key against the provider before saving.
* Cover images fall back from `gpt-image-1` to `dall-e-3` when OpenAI requires organization verification.
