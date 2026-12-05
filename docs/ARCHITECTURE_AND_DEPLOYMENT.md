# JobBuddy — Architecture & Deployment Guide

Complete reference for how JobBuddy is structured, how its services communicate, and where each component is deployed.

---

## 1. System Architecture

```mermaid
flowchart LR
    User["User Browser / Mobile"] --> FE["Frontend (Next.js 14)\nVercel"]
    Ext["Chrome Extension (MV3)"] --> API
    FE -->|"/api/* proxy"| API["Backend API (FastAPI + Uvicorn)\nRender: jobbuddy-wlea.onrender.com"]
    API <-->|"Async SQLAlchemy (:6543)"| DB[("Supabase PostgreSQL\nTransaction Pooler :6543")]
    API -->|"Enqueue tasks"| Redis[("Redis Broker & Cache")]
    Redis -->|"Consume: discovery, enrichment, ai"| Worker["Celery + Playwright Worker\nOracle Cloud VM (92.4.65.30)"]
    Worker <-->|"Sync SQLAlchemy"| DB
    Worker -->|"Headless Chromium / Scrapers"| ATS["Job Boards & ATS Portals\n(LinkedIn, Lever, Greenhouse, Ashby, etc.)"]
    API <-->|"Embeddings"| Chroma[("ChromaDB\n(Resume, Profile, Q&A Vectors)")]
    Worker <-->|"Embeddings & LLM"| LLM["Gemini / OpenAI API"]
```

### Component Breakdown

| Component | Tech Stack | Repo Path | Role |
| :--- | :--- | :--- | :--- |
| **Frontend** | Next.js 14 (App Router), React, Tailwind | `frontend/` | Dashboard UI, Search Settings, Needs Answer, Resume Tailor, History |
| **Backend API** | FastAPI, Uvicorn, Async SQLAlchemy | `backend/app/main.py`, `backend/app/api/` | REST API, Auth (JWT), DB CRUD, Celery task dispatch |
| **Worker** | Celery (`prefork`), Playwright Chromium | `backend/app/worker/tasks.py` | Job board scraping, enrichment, AI scoring, cloud auto-apply |
| **Database** | PostgreSQL (Supabase Pooler `:6543`) | `backend/app/database.py`, `backend/alembic/` | Users, profiles, Q&A pairs, queued jobs, applications |
| **Broker / Cache** | Redis | `REDIS_URL` | Celery task queue + search-active flags + geocode cache |
| **Vector Store** | ChromaDB | `backend/app/rag/` | Semantic embeddings for resume chunks, profile facts, and Q&A pairs |
| **Extension** | Chrome MV3 | `extension/` | Browser copilot for assisted form-filling |

---

## 2. Production Deployment Map

### A. Frontend — Vercel
- **Root Directory:** `frontend/`
- **API Proxy:** `frontend/src/app/api/[...path]/route.ts` forwards `/api/*` requests to the Render backend (`NEXT_PUBLIC_API_URL` / `BACKEND_URL`).
- **Performance & Caching:**
  - `preloadAppData()` in `frontend/src/lib/api.ts` warms core endpoints (`/jobs/config`, `/jobs/queue/page`, `/jobs/blocked-fields`, `/profile/`, `/history`).
  - `AvailableJobsPanel.tsx` caches loaded pages per filter key for 5 minutes and syncs only status/score changes via lightweight `POST /jobs/queue/statuses`.
- **Icons / Branding:** Green `#1F6B4F` briefcase + gold `#E8A317` check in `frontend/src/app/favicon.ico`, `frontend/src/app/icon.svg`, and `frontend/public/logo-v2.svg`.

### B. Backend API — Render (`jobbuddy-api`)
- **Primary URL:** `https://jobbuddy-wlea.onrender.com`
- **Config:** `render.yaml` (`./backend/Dockerfile`, `sh start.sh`)
- **Memory Isolation:** Set `DISABLE_EMBEDDED_WORKER=true` in Render's Environment variables so Render runs **only `uvicorn`** (~150–200 MB RAM) and never runs Playwright Chromium inside the 512 MB web container.
- **Startup (`backend/start.sh`):**
  - Checks DB tables (`users`), disposes the startup engine cleanly, and runs `alembic upgrade head` with a 5-attempt retry loop for rolling deploys.
- **Database Pooling (`backend/app/database.py`):**
  - `pool_size=2, max_overflow=3, pool_recycle=180, pool_use_lifo=True`.
  - When `DATABASE_URL` uses Supabase Transaction Pooler (`:6543`), `connect_args` automatically sets `statement_cache_size=0` and `prepared_statement_cache_size=0` for PgBouncer compatibility.

### C. Background Worker — Oracle Cloud VM (`jobbuddy-worker`)
- **Host:** Oracle Cloud Always Free (`ap-mumbai-1`, `VM.Standard.E2.1.Micro`, Ubuntu + 2 GB `/swapfile`)
- **Public IP:** `92.4.65.30` (Private VCN IP: `10.0.0.82`)
- **Security:**
  - Outbound-only worker (no web ports exposed).
  - `ufw` enabled (deny all incoming except `OpenSSH` port 22).
  - `fail2ban` + `unattended-upgrades` enabled.
  - Secrets stored outside git in `~/worker.env` with `chmod 600`.
- **Container Runtime:**
  - Built from `backend/Dockerfile` (includes Python 3.11 + Playwright Chromium + system libs).
  - Runs `celery -A app.worker.celery_app worker -Q discovery,enrichment,ai --pool=prefork --concurrency=1 --prefetch-multiplier=1 --max-memory-per-child=250000 --loglevel=info` with `--restart unless-stopped`.

> **How Render & Oracle Communicate:** Render does **not** need the Oracle VM's IP. Render enqueues Celery tasks into `REDIS_URL`, and the Oracle VM consumes from the same `REDIS_URL` and writes to the same Supabase `DATABASE_URL`.

---

## 3. Core Workflows

### Job Discovery & Multi-Location Matching
- **Config (`SearchConfigForm.tsx`):** Supports multiple locations stored as `"; "`-delimited strings in `JobSearchConfig.location` (preserving commas inside names like `"San Francisco, CA"`).
- **Scraping (`backend/app/worker/tasks.py`):** `_scrape_platform()` iterates over `split_config_locations(cfg.location)` and deduplicates listings by `job_url`.
- **Matching (`backend/app/worker/location_matcher.py`):** `location_matches_config()` passes if any configured location matches (via normalized tokens, aliases, Damerau-Levenshtein, or OpenStreetMap Nominatim bounding boxes/radii).

### Cloud Auto-Apply Pipeline
1. API marks job `applying` and dispatches `cloud_auto_apply_task` (Celery `soft_time_limit=120s`, `time_limit=150s`).
2. `_resolve_apply_portal()` fast-paths Lever (`/apply`) and Ashby (`/application`) URLs via HTTP before falling back to Playwright Chromium (with images/media/fonts blocked and a 35s `asyncio.wait_for` cap).
3. `extract_form_fields()` (`backend/app/services/scraper.py`) extracts form inputs including Lever `.application-question` / `.application-label` custom fields (`cards[...][fieldN]`).
4. `answer_form_fields()` (`backend/app/agent/orchestrator.py`) resolves answers in 4 tiers:
   - **Tier 1 (`_try_profile`):** Structured profile fields (name, email, phone, location/country of residence, LinkedIn, GitHub).
   - **Tier 2/3 (`_try_qa`):** Saved Q&A pairs using `qa_dedup.py` (`canonical_intent` + `question_similarity`).
   - **Tier 3b (`qa_rag`):** Semantic cosine lookup against ChromaDB `qa_*` embeddings.
   - **Tier 4 (LLM):** Gemini/OpenAI with automatic API key rotation on `429`.

### Needs Answer & Unblocking
- `GET /jobs/blocked-fields` hides questions already answered by Profile/Q&A and groups equivalent phrasings (`Where do you live?` / `Country of residence`, `Are you willing to relocate?` / `Can you relocate?`).
- Answering in `NeedsAnswerPanel.tsx` updates the UI optimistically in the background (never wiping in-flight answers), saves to PostgreSQL + ChromaDB embeddings, and resolves all equivalent questions via `POST /jobs/blocked-fields/resolve`.
- Once all questions for paused jobs are answered, **Retry Auto-Apply** dispatches the unblocked job IDs directly.

---

## 4. Operations Cheat Sheet (Oracle Worker)

### SSH from Windows PowerShell
```powershell
$key = "$env:USERPROFILE\Downloads\ssh-key-2026-12-05.key"
ssh -i $key ubuntu@92.4.65.30
```

### Check Logs / Status
```bash
docker ps
docker logs -f --tail 100 jobbuddy-worker
free -h   # Verify RAM + 2G swap
```

### Deploy Code Updates to Worker
```bash
cd ~/JobBuddy && git pull origin main && cd backend
docker build -t jobbuddy-worker .
docker stop jobbuddy-worker && docker rm jobbuddy-worker
docker run -d \
  --name jobbuddy-worker \
  --restart unless-stopped \
  --env-file ~/worker.env \
  jobbuddy-worker \
  celery -A app.worker.celery_app worker \
    -Q discovery,enrichment,ai \
    --pool=prefork \
    --concurrency=1 \
    --prefetch-multiplier=1 \
    --max-memory-per-child=250000 \
    --loglevel=info
```

### Required Environment Variables (Render & `~/worker.env`)
> **Never commit actual secret values to Git.**

- `DATABASE_URL` — Supabase PostgreSQL URL (use `:6543` Transaction Pooler)
- `REDIS_URL` — Shared Redis broker URL
- `SECRET_KEY` — JWT signing secret (must match between Render & Worker)
- `ENCRYPTION_KEY` — Fernet key for encrypted user API keys (must match between Render & Worker)
- `GEMINI_API_KEY` / `GEMINI_API_KEYS` — LLM & embedding key(s)
- `DISABLE_EMBEDDED_WORKER=true` — **Render only** (offloads Celery + Chromium to Oracle VM)
- `LOW_MEMORY_MODE=false` — **Oracle Worker** (or `true` if constrained)
