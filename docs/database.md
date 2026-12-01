# Database

SQLAlchemy 2.x models in `backend/app/models/` (33 tables), Alembic migration `0001_initial_schema`.
Portable types (string UUID keys, generic `JSON`) so the same models run on PostgreSQL (prod) and SQLite (dev/tests).

| Group | Tables |
|---|---|
| Identity | `users`, `user_sessions` (refresh-token families), `user_preferences`, `provider_configurations` (encrypted keys), `audit_logs` |
| Project & request | `blog_projects`, `blog_topics` |
| Research | `research_plans`, `research_tasks`, `search_queries`, `research_sources`, `extracted_articles`, `source_assessments`, `research_findings`, `verified_claims` |
| Content | `blog_outlines`, `blog_sections`, `generated_articles`, `article_versions`, `article_citations`, `seo_metadata`, `generated_images` |
| Publishing | `publishing_accounts`, `publishing_jobs`, `published_posts` |
| Execution | `jobs`, `workflow_events`, `agent_executions`, `workflow_checkpoints`, `human_approvals`, `tool_executions`, `usage_records` |
| Discovery | `followed_topics` |

* Ownership: every project-scoped table cascades from `blog_projects.user_id`; the API returns **404** for other users' ids.
* Uniqueness: `(project_id,url)` sources, `(article_id,version)`, `(article_id,number)`, `(project_id,account_key)` published posts, publishing `idempotency_key`.
* List-valued sub-attributes (keywords, key points, source-id lists) use JSON columns; entities are normalized.
* Verified: `alembic upgrade head` → `alembic check` (no drift) → `downgrade base` on SQLite. CI repeats this on PostgreSQL 16.
* LangGraph checkpoint tables are created by LangGraph's own `setup()` in the checkpoint database.
