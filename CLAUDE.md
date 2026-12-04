# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

AI-powered job application assistant. **Copilot, not autopilot**: the system finds jobs, fills forms, and answers questions; the human reviews AI answers, solves CAPTCHAs, and clicks Submit. See `PRODUCT_ROADMAP.md` for the full architecture diagram and roadmap.

Three components:
- `backend/` — FastAPI + Celery + PostgreSQL + Redis + ChromaDB (Python 3.11)
- `frontend/` — Next.js 14 dashboard (App Router, Tailwind)
- `extension/` — Chrome MV3 extension (Vite + vite-plugin-web-extension)

## Commands

### Backend (runs in Docker)

```bash
docker compose up                  # api (:8000), worker, beat, db (host :5433), redis (host :6380), chromadb (host :8001)
docker compose exec api python -m pytest                          # all tests
docker compose exec api python -m pytest tests/test_jobs.py -v    # one file
docker compose exec api alembic revision --autogenerate -m "..."  # new migration
docker compose exec api alembic upgrade head                      # apply (also runs automatically on api startup)
```

Backend code is volume-mounted into the containers with `--reload`, so edits apply live — but Celery workers do NOT auto-reload; restart the `worker` service after changing task code.

### Frontend

```bash
cd frontend
npm run dev          # localhost:3000
npm run type-check   # tsc --noEmit
npm run test         # vitest run (single test: npx vitest run src/__tests__/api.test.ts)
```

### Extension

```bash
cd extension
npm run build        # outputs to dist/ — load dist/ as unpacked extension in Chrome
npm run dev          # vite build --watch
npm run type-check
npm run test         # vitest
```

## Architecture

### Answer engine (4-tier, LLM-last) — `backend/app/agent/orchestrator.py`

Form-field answers are resolved in priority order: (1) structured profile lookup, (2) QA exact match, (3) QA fuzzy match, (4) LLM tool-calling with RAG tools (`search_knowledge_base` via ChromaDB, `get_profile_summary`). The LLM tier only fires when tiers 1–3 miss, and high-confidence LLM answers are auto-saved as new QA pairs. The orchestrator has a per-API-key quota circuit breaker (in-memory cooldown after a 429). LLM provider/key is per-user, configured in `llm_settings` and accessed via `app/agent/llm_client.py` (LangChain; supports OpenAI/Anthropic/Gemini).

### Celery task pipeline — `backend/app/worker/`

Three queues so LLM calls don't starve scrapers: `discovery` (platform searches, career-page scans), `enrichment` (`enrich_queued_job_task`), `ai` (`process_queued_job_task`). Beat fires `search_all_users_task` hourly, which checks each user's `search_interval_hours`. Flow: `search_all_users_task` → per-platform search tasks → dedupe → rows in `queued_jobs` → enrichment → AI processing or extension pickup.

**Sync vs async DB**: API routes use async SQLAlchemy (asyncpg). Celery tasks are sync — `tasks.py` converts the asyncpg URL to psycopg2 and uses one module-level engine shared across all tasks (never create per-task engines; they leak connections).

**Scrapers** are one module per source (`linkedin_scraper.py`, `google_jobs_scraper.py`, `internshala_scraper.py`, etc.). LinkedIn uses the public guest API (fragile, no auth). Google Jobs prefers SerpAPI, falls back to Playwright. Indeed is blocked (503s non-browser clients). Career pages use a 3-tier strategy: ATS direct API (Greenhouse, Lever, etc.) → LLM extraction → heuristic links.

### Two apply paths

The AI agent can answer fields without a browser (`process_queued_job_task` fills and stores answers), but actual submission needs the real DOM — the Chrome extension polls `/jobs/queue`, opens job tabs, requests answers via `POST /apply/`, fills the form, and shows a review overlay (never auto-submits in copilot mode).

### Chrome extension — `extension/src/`

- `background/service-worker.ts` — copilot loop. Uses `chrome.alarms` (not `setInterval` — Chrome kills MV3 workers after ~30s). Opens one queued job at a time; state persisted to `chrome.storage` to survive worker restarts.
- `content/linkedin.ts` / `content/generic.ts` — site-specific field extraction; `form-filler.ts` injects answers into the DOM and renders the review overlay.
- The built extension zip is mounted into the api container and served at `/extension` for download.

### Frontend

All API calls go through `frontend/src/lib/api.ts` (typed client) and Next.js rewrites (`/api/*` → `localhost:8000`) — there is no direct cross-origin fetch. `next.config.js` has trailing-slash handling that pairs with FastAPI's `redirect_slashes=False`; FastAPI router endpoints like `/profile/` need the trailing slash preserved.

### Database

Tables: `users`, `user_profiles`, `qa_pairs`, `llm_settings`, `job_search_configs`, `queued_jobs`, `applications`. Schema changes go through Alembic migrations only — never `create_all()` (it can't alter existing tables). User API keys are encrypted at rest via `app/services/crypto.py` with `ENCRYPTION_KEY`.

## Conventions

- Python deps live in `backend/pyproject.toml` with extras: base (Phase 1), `[ai]` (LangChain/ChromaDB/Playwright — installed in Docker), `[local-ai]` (optional torch-based embeddings), `[dev]` (pytest). pytest runs with `asyncio_mode = "auto"` — no `@pytest.mark.asyncio` needed.
- Scraper/test modules avoid network calls in tests — parsers are tested against inline HTML fixtures with mocks.
- Module docstrings in this codebase explain the "why" of architectural decisions (see `celery_app.py`, `orchestrator.py`, `service-worker.ts`) — keep that style when adding modules.
