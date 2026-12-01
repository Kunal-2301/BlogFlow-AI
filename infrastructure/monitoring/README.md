# Monitoring & observability

* **Health**: `GET /health` (API; used by Docker healthcheck). The worker has no HTTP port: monitor `jobs` rows with `status='running'` and a stale `heartbeat_at` (the worker auto-requeues them after `BLOGFLOW_JOB_STALE_AFTER_S`, default 120 s).
* **Structured logs**: JSON lines on stdout (`app/core/logging.py`). Ship with any log collector.
* **In-product**: `workflow_events` (live timeline), `agent_executions` (per-agent status/attempts), `tool_executions` (MCP calls), `usage_records` (tokens/cost), `audit_logs` (publish actions), Analytics page.
* **LangSmith**: `BLOGFLOW_LANGSMITH_TRACING=true` + `LANGSMITH_API_KEY` (+ optional `LANGSMITH_PROJECT`). Workflow runs are named `blogflow-workflow` and tagged with `project_id`, `user_id`, `job_id`.
* Suggested alerts: failed-job rate, jobs stuck `queued` > 5 min (no worker), `publishing_jobs.status='failed'`, estimated daily cost.
