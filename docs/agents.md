# Agents

Twelve specialist agents. Each has one responsibility, a Pydantic output schema (`backend/app/agents/schemas.py`) and
its prompt in `backend/app/agents/<name>/agent.py`. The LangGraph nodes in `backend/app/graph/nodes.py` call them,
persist results and emit events.

| # | Agent (graph id) | Does | Never does |
|---|---|---|---|
| 1 | Planner (`planner`) | category, objective, research questions, subtopics, ≤N queries (quick 5 / standard 10 / deep 20), source preferences | write the article |
| 2 | Web research (`web_research`) | runs queries **in parallel** (web/news/papers), applies freshness + domain policy, dedupes, caps per-domain share | trust a provider date over page metadata |
| 3 | Extraction (`extraction`) | polite fetch (robots.txt, per-host delay, SSRF guard), HTML/RSS/PDF parsing, structured-metadata dates, statistics, injection scrub | bypass paywalls; invent text for unavailable pages |
| 4 | Source quality (`source_quality`) | high/medium/low/unusable + primary/secondary + conflicts of interest | treat a score as verification |
| 5 | Synthesis (`synthesis`) | findings typed fact / attributed claim / trend / uncertain / conflict / gap, each with source keys + verbatim excerpt | keep a finding that cites nothing |
| 6 | Verification (`verification`) | verified / partial / conflicting / unverified / rejected; may request another research round | mark verified without a **verbatim evidence quote found in the cited source text** (deterministic check) |
| 7 | Strategy (`strategy`) | intent, angle, titles, outline with per-section findings/sources, table hints | plan sections around unsupported claims |
| 8 | Writer (`writer`, `writer_revision`) | original synthesis in the approved outline, `[S#]` citations | copy, invent quotes/stats, add a references list (generated) |
| 9 | Editorial (`editorial`) | accuracy/citation/readability/etc. issues; bounded revision (default 2 cycles) | emit numeric quality scores |
| 10 | SEO (`seo`) | title/meta/slug/keywords/tags/OG/alt, deterministic checklist | produce volume/ranking numbers |
| 11 | Cover image (`cover_image`) | concept + prompt (no text/logos/screenshots), generate, save, alt text | fail the workflow when the provider fails |
| 12 | Final validation (`final_validation`) | publishing-readiness report | publish (publishing is an explicit user API call) |

## Key design choices
* **LLM judgement is always backed by a deterministic check where one exists**: quote-in-source (verification), citation
  validity / figures-in-sources / quotation-in-sources / 8-gram close-copy overlap (`agents/guards.py`), source freshness
  (computed from verified dates).
* **Source keys** (`S1…Sn`) are derived from creation order across *all* project sources, so excluding a source never
  renumbers citations.
* **Untrusted content** is wrapped in `<<<UNTRUSTED_WEB_CONTENT …>>>` blocks and the system prompt declares it
  non-authoritative; injection-like sentences are removed at extraction time.
* **Per-agent models**: `UserPreferences.agent_models` maps agent id → model; fallbacks via `llm_fallback_models`.

## Evidence quality (v0.2)
* **Relevant passages, not page heads.** Synthesis sees each source through the passages most relevant to the topic and
  research questions; verification sees each source through the passages relevant to the findings that cite it
  (`agents/passages.py`, BM25-style, deterministic). The verbatim-quote check still runs against the *full* page text.
* Quotes elided with `...` verify only if every fragment appears **in order** and one fragment is substantial.
* Video/social/Q&A hosts (YouTube, TikTok, X, Facebook, Quora…) are dropped before extraction unless the user prefers them.
* The readiness report warns when fewer than 4 claims are supported by a verbatim quote.
