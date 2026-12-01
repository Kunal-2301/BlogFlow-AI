# Publishing

* Adapters (`backend/app/publishing/`): `native` (snapshot stored in `published_posts`, served at `/p/{slug}` with a strict CSP) and `wordpress` (REST API, Application Password; maps category/tags by name, uploads cover with alt text, meta description → excerpt, tracks external id + URL; HTTP 5xx/429/network = retryable).
* Add a platform by implementing `PublisherAdapter` (`publish`, `unpublish`) and registering it in `services/publishing.get_adapter`.
* **Always explicit**: `confirm=true` is required; the workflow never publishes. Live publish and scheduling are blocked unless the readiness report has no critical failures (title, content, valid citations, verbatim quotes, no close copy, SEO present, no editorial blockers). Warnings (cover image, unsupported figures, source diversity) do not block. Drafts to WordPress skip the readiness gate.
* Duplicate prevention: a second publish to the same destination returns `already_published` unless `republish=true`.
* **Scheduling**: `publishing_jobs` rows are claimed atomically by the worker loop; readiness is re-checked at run time; retryable errors back off (2^n minutes, 3 attempts); stale `running` jobs are recovered; changing the time reuses the job; cancel is `DELETE /blogs/{id}/schedule`.
* Export: Markdown (numbered citations + references), HTML, PDF (WeasyPrint; returns 501 with instructions if system libraries are missing).
* **WordPress is implemented against the documented REST API and unit-tested only with the native adapter and mocked flows; it has NOT been run against a real WordPress site here.**
