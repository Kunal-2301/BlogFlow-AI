# Deployment

Needs: Python 3.12 processes (API + worker), Next.js hosting (Node 22), PostgreSQL 16, optional Redis 7, persistent
storage for `/data/media`. GitHub Pages cannot host this. Suitable: a VM/Docker host, Fly.io, Render, Railway, ECS, Kubernetes.

## Docker Compose (single host)
```bash
cp .env.example .env     # set POSTGRES_PASSWORD, BLOGFLOW_SECRET_KEY, BLOGFLOW_ENCRYPTION_KEY, provider keys
docker compose up --build
# app: http://localhost:3000   API docs: http://localhost:8000/docs
docker compose run --rm backend python ../scripts/create_admin.py you@example.com 'StrongPassw0rd'   # optional admin
```
Services: `postgres`, `redis`, `migrate` (one-shot `alembic upgrade head`), `backend`, `worker`, `frontend`.
Run **at least one `worker`**; scale with `docker compose up --scale worker=3` (job claiming is atomic).

## Managed platforms
* Backend + worker: same image, commands `uvicorn app.main:app` and `python -m app.worker`. Release step: `alembic upgrade head`.
* Frontend: build with `BACKEND_URL=<internal API URL>` (the `/api/*` rewrite is baked at build time).
* Env: see `.env.example`. Production refuses to start without `BLOGFLOW_SECRET_KEY` (≥32 chars) and `BLOGFLOW_ENCRYPTION_KEY`. Rotating the encryption key invalidates stored provider secrets.
* Checkpoints: `BLOGFLOW_CHECKPOINT_URL=postgresql://…` (psycopg DSN) — separate from the asyncpg app URL.
* Put TLS in front (the API trusts `--proxy-headers`). Back up Postgres **and** the media volume.

## PDF export system libraries
`libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b` (in the backend Dockerfile). macOS: `brew install pango`.

## Local development (no Docker)
```bash
cd backend && uv sync && BLOGFLOW_EMBEDDED_WORKER=true uv run uvicorn app.main:app --reload   # SQLite, in-process worker
cd frontend && npm install && npm run dev
```
