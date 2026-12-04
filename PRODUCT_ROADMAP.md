# Job Applier — Product Roadmap & Architecture

> **Model: Copilot, not Autopilot.**
> The system does 90% of the work (finding jobs, filling forms, answering questions).
> The human does the final 10% (reviewing AI answers, solving CAPTCHAs, clicking Submit).
> This removes legal liability, stops hallucinations from damaging applications, and sidesteps
> the hardest platform-ban risks.

---

## Current System — What Exists

```
┌─────────────────────────────────────────────────────┐
│  Next.js 14 Dashboard (frontend)                    │
│  /jobs · /profile · /history · /settings · /chat    │
└──────────────────┬──────────────────────────────────┘
                   │ REST API (JWT auth)
┌──────────────────▼──────────────────────────────────┐
│  FastAPI backend                                    │
│  /apply  /jobs  /profile  /history  /settings       │
│  /auth   /chat  /extension  /analyze-ats            │
└─────────┬────────────────────┬───────────────────────┘
          │ async (asyncpg)    │ Celery tasks
┌─────────▼──────┐  ┌──────────▼────────────────────────┐
│ PostgreSQL 16  │  │ Celery Workers  (concurrency=2)   │
│ + ChromaDB     │  │                                   │
│ (RAG vectors)  │  │ Beat every 6h                     │
│                │  │  search_all_users_task             │
│ Tables:        │  │    → search_all_platforms_task    │
│  users         │  │       LinkedIn / Google           │
│  user_profiles │  │       Internshala / AccioJobs     │
│  qa_pairs      │  │    → scan_career_pages_task       │
│  llm_settings  │  │    → scan_post_sources_task       │
│  job_search_   │  │       LinkedIn posts / G-Forms    │
│   configs      │  │                                   │
│  queued_jobs   │  │ Beat at midnight                  │
│  applications  │  │  reset_daily_counters_task        │
└────────────────┘  └───────────────────────────────────┘
                              ↓ queued_jobs table
┌─────────────────────────────────────────────────────┐
│  Chrome Extension                                   │
│  Polls /jobs/queue → opens job tabs                 │
│  → POST /apply/ with form fields                    │
│  → fills DOM → auto-submit (auto-pilot)             │
│    or pauses for user review (copilot)              │
└─────────────────────────────────────────────────────┘
```

### Answer Engine (4-tier, LLM-last)
```
Field label arrives from extension
  Tier 1 → Structured profile (name/phone/email/LinkedIn — zero cost, instant)
  Tier 2 → QA exact match (normalized label == saved question)
  Tier 3 → QA fuzzy match (keyword overlap ≥ 50%)
  Tier 4 → LLM + RAG tools (only fires when Tiers 1–3 all miss)
               LLM calls search_knowledge_base (ChromaDB)
               and get_profile_summary (flat text)
               → returns {value, confidence, reasoning}
  Auto-QA → if LLM answers text field with confidence ≥ 0.7, save as new QA pair
```

### Job Discovery Sources (current)
| Source | Status | Method |
|--------|--------|--------|
| LinkedIn | Working (fragile) | Public guest API, 1 page, 25 results max, no auth |
| Google Jobs | Fixed (SerpAPI preferred, Playwright fallback) | Paginated, recency filter |
| Internshala | Working | httpx scraper |
| AccioJobs | Working | httpx scraper |
| Indeed | Blocked | Returns 503 to non-browser clients — skipped |
| Naukri | Not implemented | Needs Playwright — skipped |
| Career pages | Working | 3-tier: ATS API → LLM → heuristic links |
| LinkedIn posts | Working (needs SerpAPI key) | X-Ray Google search |
| Google Forms | Working (needs SerpAPI key) | |
| YouTube channels | Working (needs YouTube API key) | |

### ATS Direct API Support (current)
| ATS | Coverage |
|-----|----------|
| Greenhouse | Full (boards-api.greenhouse.io) |
| Lever | Full (api.lever.co/v0/postings) |
| Ashby | Full (jobs.ashbyhq.com GraphQL) |
| Workday | Not implemented |
| Taleo | Not implemented |
| iCIMS | Not implemented |
| BrassRing | Not implemented |

---

## Known Problems (prioritised)

### P0 — Will cause production outages
| # | Problem | Location | Impact |
|---|---------|----------|--------|
| 1 | No Alembic migrations — `create_all` never adds columns to existing tables | `main.py:22` | Every model change = manual ALTER TABLE or 500 errors |
| 2 | New SQLAlchemy engine created on every Celery task call | `tasks.py:_sync_session()` | Connection pool leak under load |

### P1 — Silent bugs / wrong behaviour
| # | Problem | Location | Impact |
|---|---------|----------|--------|
| 3 | `bulk_queue_jobs` API endpoint has no fuzzy dedup | `jobs.py:bulk_queue_jobs` | Extension-found jobs duplicate worker-found jobs |
| 4 | Daily apply counter race condition (no row lock) | `jobs.py:mark_job_done` | Limit bypass under auto-pilot |
| 5 | `search_interval_hours` is saved but completely ignored | `celery_app.py` | UI config has no effect |
| 6 | Indeed and Naukri listed as enabled platforms but do nothing | `tasks.py` | Users believe they're searching those sites |
| 7 | Auto-QA saves wrong answers permanently, no review mechanism | `apply.py` | Wrong LLM guess gets reused on every future application |

### P2 — Performance / reliability
| # | Problem | Location | Impact |
|---|---------|----------|--------|
| 8 | Fuzzy dedup is O(n²) across full queue | `tasks.py:_queue_listings` | Degrades as queue grows |
| 9 | `asyncio.run()` inside Celery sync worker can fail if loop exists | `google_jobs_scraper.py` | Google Jobs Playwright path silently returns empty |
| 10 | Career page LLM extraction burns API tokens on every scan | `tasks.py:_llm_extract_jobs` | Token cost grows with career URLs × scan frequency |
| 11 | LinkedIn scraper: one page, no pagination, no auth | `linkedin_scraper.py` | Max 25 jobs per run, frequent 429s |
| 12 | No rate limiting on `POST /apply/` | `apply.py` | Auto-pilot drains LLM quota in seconds |

---

## Target Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  Job Sources                                                  │
│  JSearch/Adzuna/Jooble API  LinkedIn  Greenhouse  Lever      │
│  Ashby  Workday  Indeed  Naukri  Career pages  Posts         │
└────────────────────────┬─────────────────────────────────────┘
                         │
┌────────────────────────▼─────────────────────────────────────┐
│  Normalisation Pipeline                                       │
│  • Maps all sources → unified JobRecord schema               │
│  • Detects ATS type (greenhouse/lever/workday/taleo/generic) │
│  • Keyword + level + category filter                         │
│  • Fuzzy title+company dedup (cross-source)                  │
│  • INSERT ... ON CONFLICT DO NOTHING                         │
└────────────────────────┬─────────────────────────────────────┘
                         │
              queued_jobs table
              (status: queued → applying → done/failed/paused/skipped)
                         │
┌────────────────────────▼─────────────────────────────────────┐
│  Chrome Extension (Copilot mode)                             │
│  1. Polls /jobs/queue                                        │
│  2. Opens job tab                                            │
│  3. Detects form fields                                      │
│  4. POST /apply/ → 4-tier answer engine                      │
│  5. Shows REVIEW PANEL to user (pre-filled answers)         │
│  6. User approves / edits / solves CAPTCHA                   │
│  7. Extension submits                                        │
│  OR: Auto-pilot mode skips step 5-6                         │
└──────────────────────────────────────────────────────────────┘
```

### Unified Job Record Schema (target)
```python
class UnifiedJob(BaseModel):
    id: UUID
    title: str
    company: str
    location: str                       # "Remote" | "New York, NY" | "Hybrid – London"
    location_type: Literal["remote", "hybrid", "onsite", "unknown"]
    source_url: str                     # direct apply / ATS URL
    source_platform: str                # "greenhouse" | "lever" | "linkedin" | "google" | ...
    ats_type: str | None                # "greenhouse" | "workday" | "taleo" | "generic" | None
    job_type: str | None                # "full-time" | "contract" | "internship"
    salary_min: int | None
    salary_max: int | None
    salary_currency: str | None
    description_snippet: str | None     # first ~300 chars
    posted_at: datetime | None
    discovered_at: datetime
```

---

## Open Source & API Libraries (use these, don't build from scratch)

| Need | Library / API | Notes |
|------|--------------|-------|
| Database migrations | **Alembic** | `pip install alembic` — replaces manual ALTER TABLE |
| Unified job search | **JSearch API (RapidAPI)** | $0 free tier, 10 req/month; covers LinkedIn/Indeed/Glassdoor/ZipRecruiter normalised |
| Job aggregation backup | **Adzuna API** | Free, global, REST API, good structured data |
| Job aggregation backup | **Jooble API** | Free developer API, 500 req/day |
| HTML cleaning | **trafilatura** | `pip install trafilatura` — better than manual regex strip for LLM prompts |
| API rate limiting | **slowapi** | `pip install slowapi` — FastAPI rate limiter, drop-in |
| CAPTCHA bypass (paid) | **2captcha** | ~$0.001/solve, Python SDK available |
| CAPTCHA notification | **Extension toast** | Show "Solve CAPTCHA to continue" — free, already in extension |
| LinkedIn scraping (auth) | **linkedin-api** | `pip install linkedin-api` — uses li_at cookie, more reliable than guest API |
| Playwright async compat | **nest_asyncio** | `pip install nest_asyncio` — fixes `asyncio.run()` in Celery |
| DB connection pool (Celery) | **SQLAlchemy module-level engine** | Create once at module level, reuse across tasks |
| Salary parsing | **salary-parser** or regex | Normalise "$120k–$150k", "£60,000 pa", "₹20 LPA" → (min, max, currency) |

---

## Implementation Phases

> Each phase is independently deployable. Tests listed at the end of each phase.
> **Rule:** No phase starts until previous phase tests pass.

---

### Phase 1 — Foundation Fixes (no new features, just stop the bleeding)

**Goal:** Fix the P0/P1 bugs so the system is reliable before adding anything.

#### 1.1 Add Alembic
- `pip install alembic` in backend `requirements.txt`
- `alembic init alembic` at `backend/`
- Configure `alembic/env.py` to use `settings.database_url` and import all models
- Generate initial migration from existing schema: `alembic revision --autogenerate -m "initial"`
- Add `alembic upgrade head` to Docker entrypoint (runs on container start)
- Remove `create_all` from `main.py` lifespan

**Libraries:** `alembic`

#### 1.2 Fix SQLAlchemy engine singleton in Celery
- Move `create_engine(...)` to module-level in `tasks.py` — create once, reuse
- `_sync_session()` uses the shared engine, not a new one each call

#### 1.3 Fix bulk queue dedup in API
- Extract the dedup logic from `_queue_listings` into a shared `_should_skip_job()` utility
- Apply it in `jobs.py:bulk_queue_jobs` — same keyword/level/category/fuzzy dedup as the worker
- This makes extension-discovered jobs and worker-discovered jobs go through identical filtering

#### 1.4 Fix daily apply counter race
- Use `UPDATE users SET daily_apply_count = daily_apply_count + 1 WHERE id = ?` (atomic SQL)
- Remove the Python read-modify-write pattern in `mark_job_done`

#### 1.5 Add rate limiting to /apply/
- Add `slowapi` to requirements
- Limit `POST /apply/` to 10 req/minute per user
- Prevents auto-pilot from hammering LLM quota

#### 1.6 Fix search_interval_hours
- Read `cfg.search_interval_hours` in `search_all_users_task`
- Only dispatch if `cfg.last_run_at` is None or older than `search_interval_hours`
- Celery Beat still runs every hour; the per-user check gates actual work

#### 1.7 Mark Indeed and Naukri as "coming soon" in UI
- Return `{"status": "coming_soon"}` instead of silently skipping
- Frontend shows a badge instead of pretending they work

#### 1.8 Add Auto-QA review queue
- New DB column: `qa_pairs.source = "auto" | "manual"`
- Auto-QA pairs start as `needs_review = True`
- Frontend `/profile` shows "Review AI-saved answers" panel
- User can approve (flips to `needs_review = False`) or delete

**Tests (Phase 1):**
```
tests/test_engine_singleton.py    — verify _sync_session() returns same engine
tests/test_bulk_queue_dedup.py    — POST /jobs/queue/bulk deduplicates against existing
tests/test_daily_counter.py       — concurrent /done calls produce correct count
tests/test_rate_limit.py          — 11th /apply/ within 60s returns 429
tests/test_search_interval.py     — search skipped when last_run_at < interval
```

---

### Phase 2 — Unified Job Schema + Aggregator APIs

**Goal:** Replace the fragile LinkedIn guest scraper with paid/free aggregator APIs.
Stop building per-site scrapers. One normalisation layer for all sources.

#### 2.1 Add `UnifiedJob` pydantic model
- File: `backend/app/models/unified_job.py`
- Schema as defined above (title, company, location, ats_type, salary_min/max, etc.)
- All scrapers return `list[UnifiedJob]` — not their own `NamedTuple`
- `_queue_listings` accepts `list[UnifiedJob]` and maps to `QueuedJob` columns

#### 2.2 Add JSearch API integration (primary aggregator)
- File: `backend/app/worker/jsearch_scraper.py`
- Wraps `https://jsearch.p.rapidapi.com/search`
- BYOK — user adds RapidAPI key in Settings (same pattern as SerpAPI)
- Returns `list[UnifiedJob]` with `ats_type` auto-detected from `apply_link`
- Covers: LinkedIn, Indeed, Glassdoor, ZipRecruiter, Monster in one call

#### 2.3 Add Adzuna API as fallback aggregator
- File: `backend/app/worker/adzuna_scraper.py`
- Free, 250 req/day, no user key needed (use platform key)
- Returns `list[UnifiedJob]`

#### 2.4 Save `ats_type` and `source_platform` on `QueuedJob`
- Alembic migration: add `ats_type VARCHAR(50)`, `source_platform VARCHAR(50)` columns
- Extension reads `ats_type` to decide which DOM-filling strategy to use

#### 2.5 Normalise salary into `salary_min / salary_max / salary_currency`
- Alembic migration: add `salary_min INTEGER`, `salary_max INTEGER`, `salary_currency VARCHAR(10)`
- Keep `salary_text` for display
- Salary filter in `_queue_listings` compares `salary_min` against `cfg.salary_min`

#### 2.6 Retire custom LinkedIn scraper for backend
- `linkedin_scraper.py` is kept only for the `li_at` cookie authenticated path
- Guest API path removed — replaced by JSearch/Adzuna
- Comment in code explains why (LinkedIn blocks unauthenticated backends)

**Libraries:** `rapidapi/jsearch`, `adzuna` (requests-based, no SDK needed)

**Tests (Phase 2):**
```
tests/test_unified_job.py         — UnifiedJob validation, salary normalisation
tests/test_jsearch_scraper.py     — mock RapidAPI response → list[UnifiedJob]
tests/test_adzuna_scraper.py      — mock Adzuna response → list[UnifiedJob]
tests/test_queue_listings.py      — _queue_listings accepts UnifiedJob list, maps all columns
tests/test_salary_filter.py       — jobs below salary_min are rejected
```

---

### Phase 3 — Copilot Review Panel in Extension

**Goal:** Make the extension show a review panel before submitting. User sees all
AI-filled answers, can edit any field, then clicks "Submit." Auto-pilot mode
bypasses the panel (existing behaviour, opt-in).

#### 3.1 Add `review_mode` setting
- `job_search_configs.review_mode BOOLEAN DEFAULT TRUE`
- Alembic migration
- Frontend toggle: "Review before submit" (on by default) vs "Auto-pilot"

#### 3.2 Extension review panel
- After `/apply/` returns answers, if `review_mode=true`, show a sidebar panel
- Each answer displayed with its confidence score and source ("profile" / "qa" / "ai")
- Low-confidence fields (< 0.6) highlighted in amber
- User can edit any field
- "Submit" button sends updated values back to the form and submits

#### 3.3 CAPTCHA detection and pause
- Extension detects `iframe[src*="recaptcha"]` or `iframe[src*="hcaptcha"]`
- If detected: pause auto-pilot, show notification "Solve CAPTCHA to continue"
- After user solves, extension resumes
- Optionally: integrate 2captcha API (BYOK, user adds key in Settings)

#### 3.4 ATS account creation helper
- When extension detects a "Create Account" / "Sign Up" page on an ATS:
  - Auto-fill the registration form using profile data
  - Generate a strong password
  - Save credentials in DB: `ats_credentials(user_id, ats_domain, username, encrypted_password)`
  - On future visits to same domain, auto-fill login

**Libraries:** `2captcha-python` (optional, BYOK)

**Tests (Phase 3):**
```
tests/test_review_mode_api.py     — /apply/ response includes review_required field
tests/test_captcha_detection.py   — extension content script unit test (Jest)
tests/test_ats_credentials.py     — POST /auth/ats-creds saves + retrieves encrypted
```

---

### Phase 4 — Smarter ATS Coverage

**Goal:** Add Workday and iCIMS detection. These two cover ~40% of Fortune 500 jobs.

#### 4.1 Workday detection
- Detect `myworkdaysite.com` or `wd3.myworkday.com` in career page HTML
- Extract tenant slug
- Use Workday's public jobs JSON endpoint: `https://{tenant}.wd3.myworkday.com/wday/cxs/{tenant}/jobs/search`
- Returns structured job list, no auth needed

#### 4.2 iCIMS detection
- Detect `icims.com` iframes or links in career page HTML
- Use iCIMS public job feed: `https://{tenant}.icims.com/jobs/search?ss=1&pr=100&in_iframe=1`
- Parse job cards from HTML (iCIMS has stable class names)

#### 4.3 SmartRecruiters detection
- `careers.smartrecruiters.com/{company}` — public REST API available
- `https://api.smartrecruiters.com/v1/companies/{company}/postings`

#### 4.4 Extend `_ats_extract_jobs` with new providers
- Add `_workday_fetch`, `_icims_fetch`, `_smartrecruiters_fetch` alongside existing Greenhouse/Lever/Ashby
- Each returns `list[UnifiedJob]`
- Slug extraction from URL handles company-hosted domains (e.g. `stripe.wd1.myworkday.com`)

**Tests (Phase 4):**
```
tests/test_ats_workday.py         — mock Workday JSON → list[UnifiedJob]
tests/test_ats_icims.py           — mock iCIMS HTML → list[UnifiedJob]
tests/test_ats_detection.py       — HTML snippets with each ATS marker → correct fetcher called
```

---

### Phase 5 — Match Scoring Automation

**Goal:** Auto-score every queued job on insertion. Surface the best matches first.

#### 5.1 Batch match scoring task
- New Celery task: `score_queued_jobs_task(user_id)`
- Runs after `search_all_platforms_task` completes
- Fetches all unscored jobs (match_score IS NULL) for the user
- Batches 10 jobs per LLM call (reduces cost vs one call per job)
- Persists `match_score`, `match_reason`, `match_verdict` on each

#### 5.2 Sort queue by match score
- `GET /jobs/queue` adds `order_by` param: `match_score DESC` (default), `queued_at DESC`
- Frontend shows top matches first

#### 5.3 "Skip low matches" auto-pilot gate
- Config: `auto_pilot_min_score INTEGER DEFAULT 3`
- Extension checks `match_verdict` before auto-applying
- Jobs with `match_verdict = "skip"` are automatically moved to `skipped` status

**Tests (Phase 5):**
```
tests/test_batch_scoring.py       — 10 jobs → LLM called once with batch prompt → all scored
tests/test_queue_ordering.py      — /jobs/queue returns match_score DESC by default
tests/test_autopilot_gate.py      — "skip" verdict jobs are not opened by extension
```

---

### Phase 6 — Notifications + Observability

**Goal:** User gets notified when things happen. System is observable.

#### 6.1 Telegram notifications (model columns already exist)
- Task: `notify_user_task(user_id, message, job_title, company)`
- Called after: job queued, application submitted, job paused (needs CAPTCHA / blocked field)
- Uses encrypted `telegram_bot_token` + `telegram_chat_id` from `LLMSettings`

#### 6.2 Structured task logging
- Each Celery task logs `{user_id, task, found, queued, skipped, errors, duration_ms}`
- Stored in a `task_runs` table
- `/settings/task-history` endpoint returns last 20 runs per user

#### 6.3 Health endpoint enrichment
- `GET /health` returns: DB connectivity, Redis connectivity, worker heartbeat status

**Tests (Phase 6):**
```
tests/test_telegram_notify.py     — mock Telegram API, verify message format
tests/test_task_runs.py           — completed task inserts row in task_runs
tests/test_health.py              — health endpoint checks all dependencies
```

---

## Code Quality Rules (apply to all phases)

### SRP — Single Responsibility
| File | Responsibility |
|------|---------------|
| `job_filters.py` | Keyword expansion, level detection, category exclusion. Nothing else. |
| `tasks.py` | Celery task orchestration. No scraping logic. Calls scrapers, calls filters, calls DB. |
| `*_scraper.py` | Fetch jobs from one source. Returns `list[UnifiedJob]`. No DB access. |
| `orchestrator.py` | Answer generation logic only. No DB writes. |
| `apply.py` (route) | HTTP boundary. Calls orchestrator, writes Application. No business logic. |

### Global components (already exist, always use)
| Component | Use for |
|-----------|---------|
| `Button` | All buttons everywhere |
| `AlertMessage` | All success/error messages |
| `SectionCard` | All page sections |
| `FormField` | All labeled inputs |
| `TagInput` | Keyword/tag inputs |
| `UrlListInput` | URL list inputs |

### Message state pattern (always use this, never a plain string)
```typescript
type Msg = { type: "ok" | "err"; text: string } | null
```

### Never do
- `create_engine(...)` inside a function that is called repeatedly
- `asyncio.run()` inside a Celery worker without `nest_asyncio`
- Raw `db.add(obj)` for deduplicated tables — use `INSERT ... ON CONFLICT DO NOTHING`
- Schema changes without a corresponding Alembic migration
- Inline error `<p>` tags — use `<AlertMessage>`
- Inline section `<div>` wrappers — use `<SectionCard>`

---

## Migration to Alembic — One-time Setup Commands

```bash
# Inside backend container or venv
pip install alembic
alembic init alembic

# Edit alembic/env.py to import Base and use settings.database_url
# Then:
alembic revision --autogenerate -m "initial_schema"
alembic upgrade head

# For every future model change:
alembic revision --autogenerate -m "describe_change"
alembic upgrade head
```

Add to `docker-compose.yml` api entrypoint:
```yaml
command: sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"
```

---

## Phase Completion Checklist

| Phase | Status | Tests |
|-------|--------|-------|
| Phase 1 — Foundation Fixes | **Complete** | 5 test files |
| Phase 2 — Unified Schema + Aggregators | Not started | 5 test files |
| Phase 3 — Copilot Review Panel | Not started | 3 test files |
| Phase 4 — Smarter ATS Coverage | Not started | 3 test files |
| Phase 5 — Match Score Automation | Not started | 3 test files |
| Phase 6 — Notifications + Observability | Not started | 3 test files |
