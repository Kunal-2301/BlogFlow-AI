# API (`/api/v1`, OpenAPI at `/docs`)

Auth: `POST /auth/register|login|refresh|logout`, `GET /auth/me`.
Blogs: `POST/GET /blogs` (filters: `status,q,category,page,page_size,include_archived`), `GET/PUT/DELETE /blogs/{id}`, `POST /blogs/{id}/duplicate|archive`.
Research: `POST /blogs/{id}/research/start` (409 `cost_confirmation_required` above your warn threshold; 402 over budget), `…/research/retry`, `…/research/cancel`, `…/research/plan/decision`, `GET …/research`, `GET …/sources`, `PATCH …/sources/{sid}` (include/exclude), `GET …/findings`, `GET …/events` (SSE; `Last-Event-ID`/`?after=`; `?token=` allowed).
Outline: `GET/PUT …/outline`, `POST …/outline/approve|regenerate`.
Content: `GET/PUT …/content` (`base_version` optimistic concurrency → 409 `version_conflict`), `GET …/content/versions[/{n}]`, `POST …/content/versions/{n}/restore`, `POST …/content/rewrite` (suggestion only), `POST …/content/review`, `GET …/preview`, `GET …/export?format=md|html|pdf`.
SEO: `GET/PUT …/seo`, `POST …/seo/generate`. Images: `GET …/images`, `POST …/images/generate|select|upload`, `GET /media/{id}`.
Publishing: `GET …/publish/readiness`, `POST …/publish`, `POST|DELETE …/schedule`, `POST …/unpublish`, `GET …/publications`, `GET /publishing/jobs`, `GET|POST|DELETE /publishing/accounts`; public `GET /p/{slug}`.
Analytics: `GET /analytics/overview|usage|costs`, `GET /analytics/evaluation/{blog_id}`. Settings: `GET|PUT /settings`. Trends: `GET|POST|DELETE /trends/topics`, `POST /trends/discover`. Admin: `GET /admin/overview`.

Deviations from the starting contract: `POST /blogs/{id}/generate` is **not** a separate route: the article is written by the same
workflow when the outline is approved (`outline/approve`). Errors are `{"error":{"code","message"}}`.
