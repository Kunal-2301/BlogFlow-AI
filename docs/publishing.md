# Publishing

* Adapters (`backend/app/publishing/`): `ghost`, `devto`, `hashnode` (see below), `webhook` (any website, see below), `kthedev` (see below), `native` (snapshot stored in `published_posts`, served at `/p/{slug}` with a strict CSP) and `wordpress` (REST API, Application Password; maps category/tags by name, uploads cover with alt text, meta description → excerpt, tracks external id + URL; HTTP 5xx/429/network = retryable).
* Add a platform by implementing `PublisherAdapter` (`publish`, `unpublish`) and registering it in `services/publishing.get_adapter`.
* **Always explicit**: `confirm=true` is required; the workflow never publishes. Live publish and scheduling are blocked unless the readiness report has no critical failures (title, content, valid citations, verbatim quotes, no close copy, SEO present, no editorial blockers). Warnings (cover image, unsupported figures, source diversity) do not block. Drafts to WordPress skip the readiness gate.
* Duplicate prevention: a second publish to the same destination returns `already_published` unless `republish=true`.
* **Scheduling**: `publishing_jobs` rows are claimed atomically by the worker loop; readiness is re-checked at run time; retryable errors back off (2^n minutes, 3 attempts); stale `running` jobs are recovered; changing the time reuses the job; cancel is `DELETE /blogs/{id}/schedule`.
* Export: Markdown (numbered citations + references), HTML, PDF (WeasyPrint; returns 501 with instructions if system libraries are missing).
* **WordPress is implemented against the documented REST API and unit-tested only with the native adapter and mocked flows; it has NOT been run against a real WordPress site here.**

## kthedev.com (portfolio Supabase), drafts only
* `publishing/kthedev.py` signs in to the portfolio's Supabase as a dedicated admin user with the **publishable** key
  (`sb_secret_…` and service-role JWTs are rejected when the account is added), so writes go through the site's RLS.
* It writes `blog_posts` with `status='draft'` only. Publishing or scheduling to this destination is refused (`drafts_only`),
  and the UI hides those buttons; the post is published from the site's own admin (`/admin/#/blog`).
* Body = cited Markdown (`render.markdown_body`: `[n]` citations + References, no H1), because the site renders `body_md`.
  Field limits mirror the site's schema (title 160, excerpt 400, body 100k, 10 tags, slug `^[a-z0-9]+(-[a-z0-9]+)*$`).
* Re-sending updates the row with `PATCH …?id=eq.X&status=eq.draft`: if it was published/scheduled/archived on the site,
  nothing is changed and an error explains why. New posts are plain inserts, so a slug already used by a hand-written
  post fails (409) instead of overwriting it. A post deleted on the site is recreated.
* Cover → public `media` bucket at `blog/blogflow-<uuid>.<ext>` (≤5 MB, png/jpeg/webp/avif/gif; otherwise skipped and the
  site draws its generated cover). The previous cover is deleted only if it has that prefix; failed writes remove their upload.
* Account fields: `base_url` = Supabase URL, `username` = email, `app_password` = password, plus `publishable_key` and
  `site_url`. The last three are stored together, Fernet-encrypted, in `encrypted_secret`.
* Tested with mocked GoTrue/PostgREST/Storage (`tests/test_kthedev_publisher.py`); not yet run against the live project.

## Your own website (`webhook`): any site, one click
Settings → **Your website**: paste the site URL and click *Connect website*. `POST /publishing/detect` fetches the
page (SSRF-safe): a WordPress site (`Link: …api.w.org` header or `/wp-content/` in the HTML) is routed to the WordPress
card; any other site gets a `webhook` account pointing at `<origin>/api/blogflow` (or a custom https endpoint, e.g. a
Zapier/Make/n8n hook). A signing secret is generated and **shown once**; it is stored Fernet-encrypted.
`POST /publishing/accounts/{id}/test` sends a `ping` (WordPress accounts check `/users/me` instead).

The site then appears in the Publish tab's *Destination* list, with *Publish now*, *Publish as draft*, *Schedule* and
*Unpublish* (same readiness gate, confirmation, retries and duplicate protection as other destinations).

Contract: `POST <endpoint>` with a JSON body and headers
* `X-BlogFlow-Event`: `post.publish` | `post.draft` | `post.unpublish` | `ping`
* `X-BlogFlow-Timestamp`: unix seconds; `X-BlogFlow-Signature`: `sha256=` + hex HMAC-SHA256(secret, `"{timestamp}.{raw body}"`)
* Body: `{"event", "sent_at", "external_id", "post": {title, slug, html, markdown, excerpt, category, tags, seo_title,
  meta_description, cover_image: {mime, alt, base64} | null}}` (`post` is null for unpublish/ping; cover ≤ 5 MB).
* Reply with any 2xx. Return `{"id": "...", "url": "https://..."}` so BlogFlow shows the live link and sends the same
  `external_id` on updates and unpublish. 401/403 = bad secret; 5xx/408/429/network = retried for scheduled posts;
  redirects are refused (point the account at the final URL).
* Receivers must verify the signature with a constant-time compare and reject timestamps older than ~5 minutes.
  Settings shows a ready-to-copy Next.js route handler.
* Tested with mocked HTTP (`tests/test_webhook_publisher.py`).

## Ghost, DEV (dev.to) and Hashnode
Settings → **Blogging platforms**: pick the platform, paste the URL and key, click *Connect* (a connection test runs
right away). Pasting one of these sites under *Your website* detects it (Ghost `generator` meta tag, `*.hashnode.dev`
or `cdn.hashnode.com`, `dev.to`) and pre-fills this card. Keys are Fernet-encrypted like other credentials.

| | Ghost (`ghost.py`) | DEV (`devto.py`) | Hashnode (`hashnode.py`) |
|---|---|---|---|
| Credential | Admin API key `id:secret` (custom integration); 5-min HS256 JWT per request | API key (`api-key` header) | Personal access token (GraphQL) |
| Body | HTML (`?source=html`) | cited Markdown, title separate | cited Markdown |
| Cover | uploaded via `/images/upload/` | not sent (API can't upload images) | not sent (API can't upload images) |
| Tags | category + tags, max 10 | max 4, lowercase alphanumeric | max 5, `{slug, name}` |
| Drafts | yes, updatable | yes (`published: false`), updatable | created, **not updatable** (re-send is refused) |
| Unpublish | back to draft | back to draft | **deletes the post** (`removePost`); id is cleared, next publish creates a new post. The UI asks for confirmation |
| Deleted on the site | recreated | recreated | recreated (on `NOT_FOUND`) |

* Ghost updates send the current `updated_at` (Ghost's collision check). Hashnode resolves the publication id from the
  blog host on every publish. Hashnode `external_id`s are stored as `post:<id>` / `draft:<id>`.
* 5xx/429/network errors are retryable (scheduled posts back off); 401/403 give a credential-specific message.
* Tested with mocked HTTP only (`tests/test_platform_publishers.py`); not yet run against live Ghost/DEV/Hashnode accounts.
