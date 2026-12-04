# Account Security & State Isolation Audit (`job-applier-master`)

## Scope

Audit of how `job-applier-master` isolates or shares security information, credentials, sessions, cookies, tokens, local/file storage, database records, caches, and runtime state between two different user accounts across the **FastAPI backend**, **PostgreSQL / Redis / ChromaDB**, **Celery workers / Playwright scrapers**, **Next.js frontend**, and **Chrome MV3 extension**.

---

## Summary Verdict

- **Server-side persistence and RAG are well-isolated per user**: PostgreSQL rows, API endpoints, encrypted third-party secrets, ChromaDB collections, and per-request LangChain tools are all scoped by `user_id` (`current_user.id`).
- **Client-side storage (frontend & extension) is single-account per browser profile**: `localStorage` and `chrome.storage.local` use un-namespaced global keys (`auth_token`, `user_email`, `ja_viewed_posts`), and the Chrome extension shares the browser profile's third-party site cookies/sessions across JobBuddy accounts.
- **Two backend in-memory globals can collide across accounts**: the LLM quota circuit breaker (`_quota_blocked`) keys on `api_key[:8]`, and the career-page LLM extraction cache (`_career_page_cache`) omits `user_id`/search filters from its cache key.

---

## 1. What Is Properly Isolated Per Account

### 1.1 Authentication & Request Identity
- **Password hashing**: Each user's password is salted and hashed independently with `bcrypt.hashpw(..., bcrypt.gensalt())` (`backend/app/services/auth.py:28-33`).
- **JWT identity**: `create_access_token` embeds `sub: str(user.id)` (`backend/app/services/auth.py:36-38`, `backend/app/api/routes/auth.py:43, 53`).
- **Dependency enforcement**: `get_current_user` (`backend/app/api/deps.py:13-26`) decodes the Bearer JWT, queries `User.id == user_id`, and rejects inactive or missing users with HTTP 401.

### 1.2 Database Schema & API Route Scoping
- **Foreign-key ownership**: All user-owned tables reference `users.id` (or `user_profiles.id`):
  - `UserProfile.user_id` (`backend/app/models/profile.py:15`)
  - `QAPair.profile_id` (`backend/app/models/profile.py:36`)
  - `LLMSettings.user_id` (`backend/app/models/profile.py:52`)
  - `JobSearchConfig.user_id` (`backend/app/models/job_search.py:18`)
  - `QueuedJob.user_id` (`backend/app/models/job_search.py:77`)
  - `Application.user_id` (`backend/app/models/application.py:18`)
- **Route-level tenant filtering**: Every authenticated endpoint injects `current_user: User = Depends(get_current_user)` and scopes queries to `current_user.id`:
  - `profile.py`: `_get_profile_or_404(current_user.id, db)` (`backend/app/api/routes/profile.py:26-31`), `_get_user_qa_or_404` (`profile.py:224-233`), and `delete_all_rag` (`profile.py:444-457`, which also verifies `current_user.hashed_password`).
  - `settings.py`: All `GET`/`PUT`/`DELETE` endpoints for LLM keys, SerpAPI keys, LinkedIn `li_at` cookie, AccioJobs token, Wellfound token, and Telegram credentials filter by `LLMSettings.user_id == current_user.id` (`backend/app/api/routes/settings.py:50, 74, 126, 141, 163, 187, 205, 224, 251, 269, 288, 311, 329, 348, 374, 392, 413`) and return masked hints instead of raw secrets.
  - `jobs.py`: All config and queue endpoints filter by `current_user.id` (`backend/app/api/routes/jobs.py:165, 199, 278, 347, 380, 403, 564, 579, 618, 819`).
  - `apply.py`, `history.py`, `chat.py`: All load `LLMSettings`, `UserProfile`, `QAPair`, and `Application` scoped to `current_user.id` (`backend/app/api/routes/apply.py:93-166`, `backend/app/api/routes/history.py:21-27`, `backend/app/api/routes/chat.py:73-94`).

### 1.3 Vector Store (ChromaDB) Isolation
- Each user has a dedicated ChromaDB collection named `f"u{user_id.replace('-', '')}"` (`backend/app/rag/embedder.py:33-35`, `backend/app/rag/retriever.py:21-22`).
- `store_chunks`, `delete_source`, `get_collection_stats`, `list_sources`, `delete_all`, and `retrieve` all operate exclusively on `_collection_name(user_id)` (`embedder.py:60-149`, `retriever.py:38-84`).

### 1.4 AI Agent Tools & Background Scrapers
- **Per-request tool binding**: `create_user_tools` (`backend/app/mcp/tools.py:27-77`) creates fresh LangChain tool closures bound to a single `user_id`, `provider`, `api_key`, `profile_text`, and `qa_formatted` per `/apply` call. `chat_with_profile` (`backend/app/agent/chat_agent.py:56-136`) is similarly stateless per request.
- **Ephemeral Playwright contexts**: Scrapers using Playwright (`backend/app/worker/post_sources_scraper.py:240-245, 564-580, 826-828`; `backend/app/worker/google_jobs_scraper.py:910`; `backend/app/worker/indeed_scraper.py:168`; `backend/app/services/scraper.py:78`) create a new `async_playwright()` instance and `browser.new_context()` per invocation and close them on exit. User-supplied cookies such as `li_at_cookie` (`post_sources_scraper.py:578-580`) are never persisted to a shared browser profile.
- **Celery task scoping**: Worker tasks pass explicit `user_id` / `job.user_id` and query `LLMSettings` and `JobSearchConfig` for that user only (`backend/app/worker/tasks.py:261, 286, 303, 320, 936, 943, 1584`).

---

## 2. Gaps, Shared State, and Cross-Account Mixing Risks

### 2.1 Frontend `localStorage` Overwrite & Un-scoped State (Medium/High in Shared Browser)
- **Single global auth keys**: `useAuth.ts` (`frontend/src/hooks/useAuth.ts:18-31`) and `api.ts` (`frontend/src/lib/api.ts:174, 202`) store `"auth_token"` and `"user_email"` in `localStorage` without user/session scoping.
  - **Risk**: Logging into Account B in a second tab within the same browser profile overwrites `"auth_token"` and `"user_email"`. Because `authHeader()` reads `localStorage.getItem("auth_token")` on every request (`api.ts:173-176`), any open tab for Account A immediately begins sending API requests authenticated as Account B.
- **Incomplete cleanup on 401**: On HTTP 401, `api.ts:201-203` removes `"auth_token"` from `localStorage`, but leaves `"user_email"` intact.
- **Un-scoped viewed-jobs cache**: `useViewedJobs.ts` (`frontend/src/hooks/useViewedJobs.ts:4, 9, 19`) persists viewed post IDs under a single global key `"ja_viewed_posts"` in `localStorage` and never clears it on logout, leaking Account A's viewed-post history to Account B in the same browser.

### 2.2 Chrome Extension Single-Account Storage & Ambient Browser Cookies (High in Shared Chrome Profile)
- **Single global auth keys**: `popup.ts` (`extension/src/popup/popup.ts:46-47, 227, 254`) and `service-worker.ts` (`extension/src/background/service-worker.ts:154, 297, 337, 454, 482, 501, 510, 560, 591, 611, 656`) store a single `"auth_token"` and `"user_email"` in `chrome.storage.local`.
- **Ambient third-party cookie/session sharing**: The extension operates inside the user's active Chrome profile (`extension/manifest.json:16-39`). Third-party site sessions (LinkedIn, Indeed, Naukri, Internshala, AccioJobs, Wellfound) belong to the Chrome profile, not to the JobBuddy account. If two JobBuddy accounts are used in the same Chrome profile, Account B's copilot and discovery scripts will act on third-party sites using Account A's logged-in browser cookies/sessions.
- **Incomplete 401 cleanup**: When `processNextJob` receives a 401 (`extension/src/background/service-worker.ts:349-353`), it calls `setCopilot(false)` (which clears `copilot_*` keys via `clearCurrentJob()` at line 276), but does not remove `"auth_token"` or `"user_email"` from `chrome.storage.local`.
- **Non-awaited logout cleanup**: On logout (`extension/src/popup/popup.ts:251-256`), `chrome.runtime.sendMessage({ type: "SET_COPILOT", enabled: false })` is fired without awaiting completion, while `popup.ts:254` only removes `["auth_token", "user_email", "copilot_enabled"]` (relying on the background service worker to asynchronously clear `copilot_job`, `copilot_tab_id`, `copilot_prev_tab`, `copilot_sdui_job`, `copilot_stuck_at`, and `copilot_last_fill`).

### 2.3 Backend In-Memory Process-Wide Collisions
- **LLM quota circuit breaker prefix collision**: `orchestrator.py` maintains a module-level dictionary `_quota_blocked: dict[str, float] = {}` (`backend/app/agent/orchestrator.py:43-58`) keyed by `_quota_key(api_key) = api_key[:8]`.
  - **Risk**: Provider API keys commonly share identical 8-character prefixes (e.g., OpenAI project keys `sk-proj-...` and Anthropic keys `sk-ant-a...`). If Account A triggers a 429 rate limit, `_quota_blocked["sk-proj-"]` will block Account B's LLM calls in the same process for the cooldown duration.
- **Career-page LLM extraction cache bleed**: `tasks.py` maintains a module-level `_career_page_cache: dict[str, list[dict]] = {}` (`backend/app/worker/tasks.py:119, 1570-1597`) keyed by `hashlib.sha256(f"{base_url}:{html[:2000]}".encode()).hexdigest()[:16]`.
  - **Risk**: `_llm_extract_jobs` (`tasks.py:1621`) filters extracted jobs using Account A's `cfg.keywords` and `cfg.location`. Because the cache key omits `user_id`, `keywords`, and `location`, Account B scanning the same career page URL in the same worker process receives Account A's keyword/location-filtered job results.

### 2.4 Shared Cryptographic Keys, Token Lifecycle, Logs, and CORS
- **Single shared `SECRET_KEY` and `ENCRYPTION_KEY` with hardcoded defaults**: `backend/app/config.py:20, 25` and `docker-compose.yml:13-14, 41-42, 59-60` define one application-wide JWT signing key and one Fernet encryption key (with insecure default values in `config.py`). Compromise of `ENCRYPTION_KEY` allows decryption of all users' stored LLM keys, SerpAPI keys, LinkedIn `li_at` cookies, AccioJobs JWTs, Wellfound tokens, and Telegram bot tokens.
- **No server-side JWT revocation**: JWTs are stateless with a 7-day lifetime (`backend/app/config.py:22`, `backend/app/services/auth.py:16-18, 36-46`). Client-side logout does not invalidate a token on the backend.
- **Shared error log file**: `backend/app/services/logger.py:9-28` writes all unhandled server exceptions (e.g., from `backend/app/api/routes/chat.py:111`) to a single `/app/logs/errors.log` file without per-tenant separation or secret scrubbing.
- **Extension CORS wildcard**: `backend/app/main.py:37-43` sets `allow_origins=["http://localhost:3000", "chrome-extension://*"]` with `allow_credentials=True`, allowing any installed Chrome extension to call the API (mitigated by Bearer-header auth rather than cookies).
- **Standalone FastMCP server**: `backend/app/mcp/server.py:19-57` has no authentication, though it is not mounted in `backend/app/main.py` and its tools currently return static placeholder messages.
