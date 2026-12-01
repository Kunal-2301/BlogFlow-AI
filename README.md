# BlogFlow AI
**Research smarter. Write better. Publish confidently.**

An agentic platform that researches a topic on the live web, verifies claims against the sources it actually read, and
drafts an original, cited, SEO-optimised blog post that you review, edit and publish. It will not write from claims it
cannot support.

```
topic → plan ⏸ → search → extract → assess sources → synthesize → verify → outline ⏸ → write → editorial review (bounded loop)
      → SEO → cover image → readiness check → YOU: edit · export · publish · schedule        (⏸ = human approval)
```

## What you get
FastAPI + LangGraph backend with a durable background worker · 12 specialised agents · provider-independent LLM layer
(OpenAI / Gemini / Ollama, fallbacks, retries, token + cost tracking) · Tavily / Brave / arXiv search · SSRF-safe,
robots-respecting extraction (HTML/RSS/PDF) · deterministic fact/citation/originality guards · FastMCP research + content
servers with a permissioned client · rich-text editor with suggest-don't-overwrite AI edits and version history ·
native + WordPress publishing with persistent scheduling · analytics, evaluation metrics, trend discovery · Next.js UI.

## Quick start
```bash
# Docker (Postgres + Redis + API + worker + web)
cp .env.example .env   # set POSTGRES_PASSWORD, BLOGFLOW_SECRET_KEY, BLOGFLOW_ENCRYPTION_KEY, provider keys
docker compose up --build            # http://localhost:3000

# Local, no Docker (SQLite, in-process worker)
cd backend && uv sync && BLOGFLOW_EMBEDDED_WORKER=true uv run alembic upgrade head \
  && BLOGFLOW_EMBEDDED_WORKER=true uv run uvicorn app.main:app --timeout-keep-alive 75 --reload
cd frontend && npm install && npm run dev         # http://localhost:3000
```
**To run a real blog you need two keys**: an LLM (OpenAI, Gemini, or a local Ollama) and a search provider (Tavily or
Brave). Add them in *Settings* (stored encrypted) or in `.env`. Image generation needs an OpenAI key; without it the
cover step is skipped and you can upload an image.

## Verify
```bash
cd backend  && uv run ruff check . && uv run pytest -q            # mocked providers; add `-m live` for opt-in real-API tests
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
uv run python scripts/run_evaluation.py                           # offline integrity-guard benchmark
```

## Docs
[architecture](docs/architecture.md) · [agents](docs/agents.md) · [research pipeline](docs/research_pipeline.md) · [database](docs/database.md) ·
[API](docs/api.md) · [security](docs/security.md) · [evaluation](docs/evaluation.md) · [publishing](docs/publishing.md) · [deployment](docs/deployment.md) · [monitoring](infrastructure/monitoring/README.md)

## Honest status
See "Verification status" in [docs/architecture.md](docs/architecture.md#verification-status) for exactly what was run versus what is unverified
(notably: no real LLM/search/WordPress/Postgres/Docker execution has been performed in the build environment).
