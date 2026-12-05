# Architectural & Performance Audit: `job-applier-master`

**Date:** 2026-12-05  
**Scope:** End-to-end audit of database pooling, FastAPI routes, Celery worker concurrency, browser/Playwright lifecycle, Redis/Nominatim caching, and Next.js frontend data flow.

---

## P0 — Critical (Broken Paths, Pool Exhaustion, & OOM/CPU Bottlenecks)

### 1. Tiny DB Connection Pool Saturated by Frontend Burst + Embedded Worker
- **Locations:**
  - `backend/app/database.py`: `engine = create_async_engine(..., pool_size=2, max_overflow=3, pool_timeout=15)`
  - `backend/app/worker/tasks.py`: `_engine = create_engine(..., pool_size=1, max_overflow=1)`
  - `frontend/src/lib/api.ts`: `preloadAppData()`
  - `frontend/src/components/NavBar.tsx`: `useEffect` calling `preloadAppData()` + `getBlockedFields()`
- **Root Cause:** The FastAPI async engine allows at most **5 total connections** (`2 + 3` overflow). On initial authenticated load, `NavBar` triggers `preloadAppData()` (parallel `GET` requests) simultaneously with `NavBar`'s own `getBlockedFields()` and the active page's `useEffect` fetches. Additionally, `preloadAppData()` requests `/history?limit=100&offset=0` **without `slim=true`**, pulling 100 full `ai_answers` JSON blobs.
- **Impact:** Immediate DB pool contention on every page load/login, queuing HTTP handlers up to `pool_timeout=15s` and spiking memory/serialization latency.
- **Concrete Fix:**
  1. Make `pool_size` / `max_overflow` configurable via env (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`) with higher defaults outside 512 MB single-container mode, and use `slim=true` in `preloadAppData()` (`/history?limit=50&offset=0&slim=true`).
  2. Deduplicate in-flight `GET` requests in `api.ts` (or adopt SWR/React Query) instead of firing duplicate `preloadAppData()` + page-level fetches.

### 2. Full-Table Python-Side Filtering, Sorting & Pagination in `/jobs/queue/page`
- **Locations:**
  - `backend/app/api/routes/jobs.py`: `_load_queue_rows`, `queue_page`
- **Root Cause:** `queue_page` calls `_load_queue_rows(..., limit=None)`, which executes `SELECT * FROM queued_jobs WHERE user_id = ...` (all rows for the user) AND `SELECT job_url FROM applications WHERE user_id = ...` into Python memory. It then deduplicates, runs geo/degree/experience filtering (`_filter_by_cfg` in `asyncio.to_thread`), computes facets, filters, sorts in Python, and only *then* slices `filtered[offset:offset+limit]`. On `_CFG_FILTER_CACHE` miss (per-process dict, lost on restart or across workers), it fetches **every** `QueuedJob.description` (up to 8 KB each) into Python memory.
- **Impact:** O(N) memory, DB bandwidth, and CPU on every uncached filter/sort/page request.
- **Concrete Fix:**
  1. Push `source`, `verdict`, `q` (`ILIKE` / GIN trigram), `order` (`priority_score`, `posted_at`, `queued_at`), and `LIMIT/OFFSET` into SQL.
  2. Persist geo/degree/experience eligibility flags on `QueuedJob` during enrichment/ingest (invalidated only when `JobSearchConfig` changes) instead of recomputing regexes + geo checks across all rows at read time.

### 3. Cache Key & Missing-Column Bugs in `jobs.py`
- **Locations:**
  - `backend/app/api/routes/jobs.py`: `list_queue`, `resolve_blocked_field`, `sync_queue_statuses`
  - `backend/app/models/job_search.py`: `QueuedJob`
- **Root Cause:**
  1. `list_queue` reads `user_cache_get(uid, "queue_stats")` — the same cache namespace written by `queue_stats`. If `queue_stats` is cached, `GET /jobs/queue` returns a `QueueStats` dict instead of `list[QueuedJobResponse]`, failing FastAPI response validation (500).
  2. `resolve_blocked_field` (`POST /jobs/blocked-fields/resolve`) reads `user_cache_get(uid, "blocked_fields")` and returns early if cached, silently skipping the DB mutation.
  3. `sync_queue_statuses` selects `QueuedJob.apply_step`, which does not exist on `QueuedJob`, causing an `AttributeError` at runtime.
- **Concrete Fix:** Fix `list_queue` cache namespace (or use `"queue"`), remove the cache read from `POST /blocked-fields/resolve` (only invalidate after commit), and either add `apply_step` to `QueuedJob` + Alembic migration or remove it from `sync_queue_statuses`.

### 4. Single-Container Co-Location & Sequential Chromium Thrashing in Cloud Auto-Apply
- **Locations:**
  - `backend/start.sh`: runs `celery worker --pool=prefork --concurrency=1` inside the same 512 MB container as `uvicorn`
  - `backend/app/services/browser_limits.py`: `launch_chromium`, `_acquire_blocking` (`time.sleep(0.5)` polling on `fcntl.flock`)
  - `backend/app/worker/tasks.py`: `cloud_auto_apply_task` → `_prepare_and_submit` → `_resolve_apply_portal` → `compile_tex_or_text_to_pdf` (`backend/app/services/tex_pdf.py`) → `_run_cloud_apply`
  - `backend/app/services/scraper.py`: `_playwright_fetch`, `fetch_page_async`
- **Root Cause:**
  - A single `cloud_auto_apply_task` can launch and close **up to 3 separate headless Chromium processes sequentially** (`_resolve_apply_portal` → `tex_pdf` → `_run_cloud_apply`). Each Chromium cold-start takes 1–3s and ~150–250 MB RAM.
  - On single-container deployments (`start.sh`), `uvicorn` and Celery share 512 MB RAM and `/tmp/jobbuddy-chromium.lock`, so one browser task blocks all other browser users for up to 240s.
  - `fetch_page_async` has no semaphore in non-low-memory mode, allowing unbounded concurrent Chromium launches from `/jobs/analyze-ats`.
- **Concrete Fix:**
  1. Reuse a single browser/context within `_prepare_and_submit` (resolve portal + fill/submit in the same `BrowserContext`).
  2. Use a lightweight pure-Python PDF generator for text resumes instead of booting Chromium in `tex_pdf.py`.
  3. Apply an `asyncio.Semaphore` in `fetch_page_async` as well.

---

## P1 — High Impact (Blocking I/O, Sequential Loops, & Latency)

### 5. Blocking Synchronous I/O Inside `async def` FastAPI Routes & Unpooled Redis
- **Locations:**
  - `backend/app/api/routes/jobs.py`: `trigger_search` (`is_search_active`, `mark_search_active`), `scan_post_sources` (sync `redis_client().ttl` / `.set`)
  - `backend/app/api/routes/profile.py`: `upload_resume` (`extract_text_from_pdf`, `write_bytes`), `get_resume_pdf` (`read_bytes`, `_text_to_pdf_bytes`)
  - `backend/app/api/routes/ats.py`: `check_ats_score` (`inspect_pdf`, CPU-bound `score_resume`)
  - `backend/app/worker/location_matcher.py`: `_redis()` creates a new `redis.Redis.from_url(...)` instance on every `_cache_get` / `_cache_set` call.
- **Impact:** Blocks the `uvicorn` asyncio event loop during PDF parsing, disk I/O, and Redis calls; unpooled Redis clients add TCP/TLS handshake overhead on every lookup.
- **Concrete Fix:**
  1. Use a shared `redis.asyncio` client (for FastAPI) and a module-level `redis.ConnectionPool` (for sync worker/`location_matcher`).
  2. Offload CPU/disk-bound PDF extraction (`extract_text_from_pdf`, `inspect_pdf`, `score_resume`) and file I/O to `asyncio.to_thread(...)`.

### 6. Sequential Scraping & Enrichment Loops + `time.sleep` in Celery Workers
- **Locations:**
  - `backend/app/worker/tasks.py`: `_scrape_platform` (sequential per location), `_scan_career_pages` (sequential in `LOW_MEMORY_MODE`), `revalidate_queued_jobs_task` (sequential with `_time.sleep(1)`), `enrich_queued_job_task` (`_time.sleep(0.2)`).
  - `backend/app/worker/acciojobs_scraper.py`, `indeed_scraper.py`, `internshala_scraper.py`, `naukri_scraper.py`, `wellfound_scraper.py`: synchronous `time.sleep(...)` inside scraper loops.
- **Impact:** Running a single worker listening to `-Q discovery,enrichment,ai` lets slow scrapes starve `cloud_auto_apply_task` and `enrich_queued_job_task` for minutes.
- **Concrete Fix:**
  1. Run separate worker processes/containers for `discovery`, `enrichment`, and `ai` in `docker-compose.yml` / `docker-compose.prod.yml`.
  2. Use `httpx.AsyncClient` with bounded concurrency (`asyncio.Semaphore(5-10)`) inside `scan_career_pages` and `revalidate_queued_jobs_task`.

### 7. Nominatim Geocoding Bottleneck in `location_matcher.py`
- **Locations:**
  - `backend/app/worker/location_matcher.py`: `_geocode`, `_match_single_location`
- **Root Cause:** `_geocode` makes synchronous `httpx.get(..., timeout=5.0)` calls to `nominatim.openstreetmap.org` without connection pooling, and `_match_single_location` passes `allow_network=True` for `cfg_geo` even when `allow_network=False` was requested by `_load_queue_rows`.
- **Concrete Fix:** Respect `allow_network` for `cfg_geo` on the API read path, reuse a shared `httpx.Client`, and pool the Redis client in `_redis()`.

### 8. Sequential `analyzeAll` Loop & `setInterval` Churn in Frontend
- **Locations:**
  - `frontend/src/components/jobs/AvailableJobsPanel.tsx`:
    - `analyzeAll`: sequential `for (const job of unscored) { await api.jobs.analyzeMatch(job.id); }`.
    - `useEffect` polling `syncCachedStatuses` every 4s has `jobs` in its dependency array, tearing down and restarting the `setInterval` on every `jobs` state update.
    - Duplicate `getBlockedFields` / `getConfig` / `getSearchStatus` calls across `NavBar` and `AvailableJobsPanel`.
- **Concrete Fix:**
  1. Add a batched backend endpoint `POST /jobs/queue/match-bulk` (or run `analyzeMatch` with bounded concurrency of 3–5).
  2. Use a `jobsRef` inside the polling `useEffect` so the 4s `setInterval` is not recreated on every state change.

---

## P2 — Medium Impact (Proxy Hop, Dev-Mode Overhead, & Missing DB Indexes)

### 9. Next.js Proxy Buffering + `uvicorn --reload`
- **Locations:**
  - `frontend/src/app/api/[...path]/route.ts`: buffers full `await req.arrayBuffer()` and `await upstream.arrayBuffer()` in Node.js for every API request.
  - `docker-compose.yml`: `uvicorn ... --reload` with bind-mount watcher overhead.
- **Concrete Fix:** Stream proxy responses (`upstream.body`) instead of buffering `arrayBuffer()`, or point `NEXT_PUBLIC_API_URL` directly to FastAPI in production with CORS.

### 10. Missing Indexes on High-Frequency Queries
- **Locations:**
  - `backend/app/models/job_search.py`: `QueuedJob` lacks indexes for `(user_id, enrich_status, queued_at)` (used by `requeue_stale_enrichment_task`) and `(user_id, job_fingerprint)` (used by `build_seen_state`).
  - `backend/app/models/profile.py`: `QAPair.profile_id` and `SavedResume.profile_id` have no explicit index declarations (PostgreSQL does not auto-index FK columns).
- **Concrete Fix:** Add an Alembic migration indexing `(user_id, enrich_status, queued_at)`, `(user_id, job_fingerprint)`, `qa_pairs(profile_id)`, and `saved_resumes(profile_id)`.
