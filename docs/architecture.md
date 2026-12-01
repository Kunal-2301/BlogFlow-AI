# BlogFlow AI — Architecture

## Components
| Component | Tech | Role |
|---|---|---|
| API | FastAPI, Pydantic v2 | REST under `/api/v1`, SSE event stream, JWT auth |
| Worker | Python process (`python -m app.worker`) | Claims durable jobs from DB, runs LangGraph workflows, publishes scheduled posts |
| Workflow | LangGraph + SQLite/Postgres checkpointer | Multi-agent pipeline with interrupts, resume, cancellation |
| DB | PostgreSQL (prod) / SQLite (dev, tests) | All state; portable SQLAlchemy 2 models; Alembic migrations |
| Redis | optional | Rate-limit counters + pub/sub wake-ups. Correctness never depends on it |
| MCP | FastMCP | Research and Content servers + permissioned client |
| Frontend | Next.js, TypeScript, Tailwind | Workspace UI |

## Key decisions
1. **Durable DB-backed jobs.** `jobs` table + `FOR UPDATE SKIP LOCKED` (Postgres) claim. Workflow survives browser closure and API restarts; the worker heartbeats, stale jobs are reclaimed.
2. **Events are persisted** in `workflow_events`; the SSE endpoint tails the table (`Last-Event-ID` replay). UI shows only real backend events.
3. **Provider abstraction** for LLM / search / image / publishing: each has an interface, a registry, and a real implementation. Mock adapters live in `tests/` only and are never reachable from production config.
4. **Untrusted web content** is wrapped in delimited data blocks and never placed in the system/instruction channel; SSRF guard validates every URL and every redirect hop.
5. **Human-in-the-loop** uses LangGraph `interrupt()` for plan approval and outline approval. Publishing is never part of the graph: it requires an explicit API call.
6. **Bounded loops**: additional research ≤ N, revision cycles ≤ N, per-run token and cost budgets.

## Workflow graph
```
understand_plan → [plan_approval*] → web_search → extract → assess_sources → synthesize → verify
   verify → (insufficient evidence & budget left) → web_search
   verify → outline → [outline_approval*] → write → review
   review → (issues & revisions left) → revise → review
   review → seo → cover_image → final_validation → READY_FOR_REVIEW (user: edit/save/publish/schedule)
```
`*` = human interrupt (configurable; can be auto-approved by the user preference, never for publish).

## Verification status
Run and passing in the build environment: backend ruff + **109 tests** (mocked LLM/search; real HTTP fetching, extraction, DB, LangGraph with
SQLite checkpoints, FastMCP in-memory transport), Alembic up/check/down on **SQLite**, evaluation dataset, `pip-audit` and `npm audit` (no findings),
frontend lint + typecheck + **24 tests** + production build, a live smoke run (API+worker+Next proxy; missing-credential failure path).

**Not verified (no credentials / unavailable here):** real OpenAI/Gemini/Ollama calls, real Tavily/Brave calls (adapters are tested against
mocked HTTP), real image generation, a real WordPress site, PostgreSQL (migrations/runtime — CI job provided), Docker build/compose runtime
(daemon was down; `docker compose config` validates), PDF rendering (native pango missing locally; endpoint degrades to a 501 with instructions),
LangSmith, Ragas/DeepEval (not installed), and the UI against *real* model output (a 28-step headless-Chromium run against the real API/worker with scripted LLM/search passed, screenshots reviewed; see `scripts/ui_e2e/`).

A real end-to-end run on the developer's machine (OpenAI + Tavily) completed: plan → search → extraction → assessment →
synthesis → verification → outline → writing → editorial loop → SEO → validation. Docker and PostgreSQL remain unverified.
