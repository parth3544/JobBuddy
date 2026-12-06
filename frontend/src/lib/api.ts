/**
 * Typed API client for the FastAPI backend.
 * All calls go through Next.js's /api proxy (next.config.js → http://localhost:8000).
 * The JWT token is read from localStorage on every request so it stays fresh.
 */

const BASE = "/api";

// ─── Shared types ─────────────────────────────────────────────────────────────

export interface UserProfile {
  id: string;
  user_id: string;
  full_name: string | null;
  phone: string | null;
  location: string | null;
  linkedin_url: string | null;
  github_url: string | null;
  resume_text: string | null;
  resume_mode?: "auto_select" | "fixed";
}

export interface SavedResume {
  id: string;
  label: string;
  target_role: string | null;
  resume_text: string;
  is_default: boolean;
  char_count: number;
}

export interface ResumeRankPreviewItem {
  id: string;
  label: string;
  target_role: string | null;
  is_default: boolean;
  score: number;
  ats_score: number;
  role_bonus: number;
  matched_keywords: string[];
  reason: string;
}

export interface ResumeRankPreviewResponse {
  mode: string;
  selected_resume_id: string | null;
  selected_resume_label: string | null;
  reason: string;
  ranked: ResumeRankPreviewItem[];
}

export interface QAPair {
  id: string;
  question: string;
  answer: string;
  category: string | null;
  needs_review: boolean;
}

export interface LLMSettingsResponse {
  provider: string;
  model_name: string;
  api_key_hint: string;
  api_key_hints?: string[];
  embedding_capable: boolean;
  /** Set when the saved model cannot be used (e.g. a retired Gemini model). */
  model_warning?: string | null;
}

export interface AvailableModelOption {
  id: string;
  label: string;
  /** True for models a free Gemini (AI Studio) key can normally call. */
  free_tier?: boolean;
}

export type LLMTestStatus = "ok" | "invalid_key" | "model_unavailable" | "quota" | "error";

export interface LLMTestResult {
  status: LLMTestStatus;
  message: string;
  model_name: string;
  suggested_model?: string | null;
  switched_to?: string | null;
  retry_after_seconds?: number | null;
  key_results: { key_hint: string; status: LLMTestStatus }[];
}

export interface Application {
  id: string;
  job_url: string;
  job_title: string | null;
  company_name: string | null;
  platform: string;
  status: string;
  avg_confidence: number;
  /** null in slim history lists; load with api.history.get(id). */
  ai_answers: Record<string, { value: string | string[]; confidence: number; reasoning: string }> | null;
  error_message?: string | null;
  created_at: string;
}

export interface CareerPageItem {
  url: string;
  category: string;
  label?: string | null;
}

export interface CareerCatalogPackage {
  id: string;
  label: string;
  description: string;
  region: string;
  count: number;
}

export interface CareerCatalogEntry {
  company: string;
  url: string;
  ats: string;
  package: string;
  regions: string[];
}

export interface CareerCatalogResponse {
  packages: CareerCatalogPackage[];
  total: number;
  entries: CareerCatalogEntry[];
}

export interface JobSearchConfig {
  id?: string;
  keywords: string[];
  location: string | null;
  remote_only: boolean;
  experience_levels: string[];
  max_daily_applies: number;
  search_interval_hours: number;
  enabled: boolean;
  last_run_at?: string | null;
  // Enhanced filters
  salary_min: number | null;
  salary_currency: string;    // "USD" | "INR"
  job_types: string[];
  company_blacklist: string[];
  career_page_urls: string[];
  career_pages?: CareerPageItem[];
  career_categories?: string[];
  career_page_packages?: string[] | null;
  // Social post sources
  linkedin_post_sources: string[];
  youtube_sources: string[];
  // Auto-pilot
  auto_pilot_enabled: boolean;
  auto_submit_delay: number;
  // Smart autopilot guardrails (backend/app/services/autopilot_policy.py)
  autopilot_min_match_score?: number;      // 1-5
  autopilot_allow_ai_answers?: boolean;
  autopilot_company_cooldown_days?: number; // 0 = off
  // Platforms to auto-search
  platforms: string[];
  // How many days back each scraper looks for new postings
  search_days: number;
}

export interface QueuedJobItem {
  id: string;
  job_url: string;
  job_title: string | null;
  company_name: string | null;
  location: string | null;
  status: string;
  queued_at: string;
  // Enhanced fields
  salary_text: string | null;
  description_snippet: string | null;
  easy_apply: boolean;
  source: string | null;
  blocked_fields: string[] | null;
  error_message: string | null;
  apply_step?: string | null;
  match_score: number | null;
  match_reason: string | null;
  match_verdict: string | null;
  // ETL enrichment fields
  skills: string[] | null;
  experience_years: string | null;
  job_level: string | null;
  job_type: string | null;
  description: string | null;
  enrich_status: string | null;
  apply_mode?: "cloud" | "copilot";
  /** Seniority the server filtered on (set by /jobs/queue/page). */
  level?: string | null;
  priority_score?: number | null;
  /** When the employer published the job (ISO, UTC), if the source gives it. */
  posted_at?: string | null;
}

/** Server-side sort for /jobs/queue/page. "best" = priority, then newest. */
export type QueueOrder = "best" | "newest" | "score" | "salary";

export interface QueuePageParams {
  status?: string;          // "" = every status except pending_enrichment
  matchConfigLocation?: boolean;
  q?: string;
  source?: string;
  location?: string;
  verdict?: string;
  level?: string;           // "__config__" | "" | a level name
  order?: QueueOrder;
  offset?: number;
  limit?: number;
}

export interface QueuePage {
  items: QueuedJobItem[];
  total: number;
  offset: number;
  limit: number;
  facets: { sources: string[]; locations: string[]; levels: string[]; unscored: number };
}

export interface QueueStats {
  queued: number;
  applying: number;
  done: number;
  failed: number;
  skipped: number;
  paused: number;
  pending_enrichment: number;
  total: number;
}

export interface BlockedQuestionItem {
  question: string;
  job_count: number;
  field_type?: string;
  options?: string[];
  required?: boolean;
  suggested_answer?: string;
}

export interface BlockedFieldsResponse {
  blocked_questions: BlockedQuestionItem[];
  paused_job_count: number;
}

export interface DashboardSummary {
  applications: Application[];
  stats: QueueStats;
  blocked_questions_count: number;
  paused_job_count: number;
  auto_pilot_enabled: boolean;
}

export interface ATSAnalysisResult {
  url: string;
  page_title: string | null;
  visible_text: string;
  form_fields: Array<{
    label: string;
    name: string;
    type: string;
    required: boolean;
    placeholder: string;
    options: string[];
  }>;
  rendered_with_playwright: boolean;
}

export interface RAGStats {
  collection: string;
  count: number;
  sources: Record<string, number>;
}

export interface RAGSources {
  sources: Record<string, number>;
  total_chunks: number;
}

export interface ParsedResumeFields {
  name: string | null;
  email: string | null;
  phone: string | null;
  location: string | null;
  linkedin_url: string | null;
  github_url: string | null;
  skills: string[];
  years_of_experience: number | null;
  summary: string | null;
}

export interface AutoSearchConfigSummary {
  keywords: string[];
  location: string | null;
  experience_levels: string[];
  job_types: string[];
  source: string;
  model_used: string | null;
}

export interface ResumeUploadResult {
  message: string;
  characters_extracted: number;
  embedding_status: string;
  parsed_fields: ParsedResumeFields;
  profile_suggestions: Partial<Omit<UserProfile, "id" | "user_id" | "resume_text">>;
  search_config?: AutoSearchConfigSummary;
}

export interface ChatResponse {
  reply: string;
  saved_qa: number;
}

export interface ATSPillarScore {
  key: string;
  label: string;
  score: number;
  max_score: number;
  weight: number;
  status: "strong" | "fair" | "weak";
  findings: string[];
}

export interface SearchStatus {
  searching: boolean;
  pending_enrichment: number;
  queued: number;
  last_run_at: string | null;
  platforms: string[];
  enabled: boolean;
}

export interface ATSRecommendation {
  priority: "high" | "medium" | "low";
  category: string;
  message: string;
  source?: "rule" | "ai";
}

export interface ATSParsedSummary {
  name: string | null;
  email: string | null;
  phone: string | null;
  location: string | null;
  linkedin_url: string | null;
  github_url: string | null;
  years_of_experience: number | null;
  detected_skills: string[];
  detected_sections: string[];
  word_count: number;
  page_count: number | null;
}

export interface ATSScoreCheckResult {
  overall_score: number;
  grade: string;
  mode: "jd_match" | "general_audit";
  pillars: ATSPillarScore[];
  matched_keywords: string[];
  missing_keywords: string[];
  recommendations: ATSRecommendation[];
  parsed_summary: ATSParsedSummary;
}

// ─── HTTP core ────────────────────────────────────────────────────────────────

export function authHeader(): HeadersInit {
  const token = typeof window !== "undefined" ? localStorage.getItem("auth_token") : null;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// The host (Render) answers 502/503/504 with its own HTML page while the
// backend restarts or is busy. Showing that HTML as an error put a whole web
// page into the notice box; say what happened instead.
const GATEWAY_MESSAGE =
  "The server is restarting or busy. Your saved jobs are safe. Try again in a minute.";

async function parseErrorMessage(res: Response): Promise<string> {
  const text = await res.text();
  let message = `${res.status} ${res.statusText}`;
  const looksLikeHtml = /^\s*<(!doctype|html)/i.test(text);
  if (looksLikeHtml || ([502, 503, 504].includes(res.status) && !text.trim().startsWith("{"))) {
    return GATEWAY_MESSAGE;
  }
  try {
    const json = JSON.parse(text);
    message = typeof json.detail === "string"
      ? json.detail
      : Array.isArray(json.detail)
      ? json.detail.map((d: { msg?: string }) => d.msg ?? d).join(", ")
      : text || message;
  } catch {
    message = text || message;
  }
  return message;
}

const _preloadCache = new Map<string, { data: unknown; expiresAt: number }>();
const _PRELOAD_TTL_MS = 120_000;

export function clearApiPreloadCache() {
  _preloadCache.clear();
  if (typeof window !== "undefined") {
    try {
      window.localStorage.removeItem("jb_queue_cache_v1");
      window.localStorage.removeItem("jb_dashboard_cache_v1");
    } catch { /* ignore */ }
  }
}

export function preloadAppData() {
  if (typeof window === "undefined" || !localStorage.getItem("auth_token")) return;
  const targets = [
    "/jobs/queue/page?status=queued&match_config_location=true&level=__config__&order=best&offset=0&limit=20",
    "/jobs/dashboard",
    "/jobs/config",
    "/jobs/blocked-fields",
    "/jobs/search-status",
    "/jobs/queue/stats",
    "/profile/",
    "/history?limit=100&offset=0&slim=true",
    "/settings/llm",
  ];
  void (async () => {
    for (const path of targets) {
      if (!localStorage.getItem("auth_token")) break;
      const existing = _preloadCache.get(path);
      if (existing && existing.expiresAt > Date.now()) continue;
      if (_inflightGets.has(path)) {
        try {
          await _inflightGets.get(path);
        } catch { /* ignore */ }
        continue;
      }
      const p = (async () => {
        const res = await fetch(`${BASE}${path}`, {
          headers: { "Content-Type": "application/json", ...authHeader() },
        });
        if (!res.ok) throw new Error(String(res.status));
        const data = await res.json();
        _preloadCache.set(path, { data, expiresAt: Date.now() + _PRELOAD_TTL_MS });
        return data;
      })().finally(() => { _inflightGets.delete(path); });
      _inflightGets.set(path, p);
      try {
        await p;
      } catch { /* ignore background preload errors */ }
      await new Promise((r) => setTimeout(r, 120));
    }
  })();
}

const _inflightGets = new Map<string, Promise<unknown>>();

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method || "GET").toUpperCase();
  if (method !== "GET" && path !== "/jobs/queue/statuses") {
    _preloadCache.clear();
  } else if (method === "GET" && typeof window !== "undefined" && localStorage.getItem("auth_token")) {
    const cached = _preloadCache.get(path);
    if (cached && cached.expiresAt > Date.now()) {
      _preloadCache.delete(path);
      return cached.data as T;
    }
    const inflight = _inflightGets.get(path);
    if (inflight) {
      return inflight as Promise<T>;
    }
  }
  const run = async (): Promise<T> => {
    const res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...authHeader(),
        ...init?.headers,
      },
    });
    if (!res.ok) {
      const message = await parseErrorMessage(res);
      // On 401, clear the stale token and email so AuthGuard redirects to /login on next render
      if (res.status === 401 && typeof window !== "undefined") {
        localStorage.removeItem("auth_token");
        localStorage.removeItem("user_email");
      }
      throw new Error(message);
    }
    // 204 No Content — nothing to parse
    if (res.status === 204) return undefined as T;
    return res.json() as Promise<T>;
  };

  if (method === "GET" && !init?.signal) {
    const p = run().finally(() => { _inflightGets.delete(path); });
    _inflightGets.set(path, p);
    return p;
  }
  return run();
}

// ─── API surface ──────────────────────────────────────────────────────────────

export const api = {
  auth: {
    login: (email: string, password: string) =>
      request<{ access_token: string }>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      }),
    register: (
      email: string,
      password: string,
      details?: {
        full_name?: string;
        phone?: string;
        location?: string;
        linkedin_url?: string;
        target_role?: string;
      }
    ) =>
      request<{ access_token: string }>("/auth/register", {
        method: "POST",
        body: JSON.stringify({ email, password, ...details }),
      }),
  },

  profile: {
    get: () => request<UserProfile>("/profile/"),
    update: (data: Partial<Omit<UserProfile, "id" | "user_id" | "resume_text">>) =>
      request<UserProfile>("/profile/", { method: "PATCH", body: JSON.stringify(data) }),
    uploadResume: async (file: File): Promise<ResumeUploadResult> => {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch(`${BASE}/profile/resume`, {
        method: "POST",
        headers: authHeader() as Record<string, string>,
        body: form,
      });
      if (!res.ok) {
        throw new Error(await parseErrorMessage(res));
      }
      return res.json();
    },
    fetchResumePdfBlob: async (): Promise<Blob> => {
      const res = await fetch(`${BASE}/profile/resume-pdf`, {
        headers: authHeader() as Record<string, string>,
      });
      if (!res.ok) {
        throw new Error(await parseErrorMessage(res));
      }
      return res.blob();
    },
    fetchSavedResumePdfBlob: async (resumeId: string): Promise<Blob> => {
      const res = await fetch(`${BASE}/profile/resumes/${resumeId}/pdf`, {
        headers: authHeader() as Record<string, string>,
      });
      if (!res.ok) {
        throw new Error(await parseErrorMessage(res));
      }
      return res.blob();
    },
    reindexResume: () => request<{ message: string }>("/profile/resume/reindex", { method: "POST" }),
    getOverleafTemplate: () =>
      request<{ has_template: boolean; filename: string | null; tex_source: string }>("/profile/overleaf-template"),
    uploadOverleafTemplate: async (file: File): Promise<{ message: string; filename: string; characters: number }> => {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch(`${BASE}/profile/overleaf-template`, {
        method: "POST",
        headers: authHeader() as Record<string, string>,
        body: form,
      });
      if (!res.ok) {
        throw new Error(await parseErrorMessage(res));
      }
      return res.json();
    },
    deleteOverleafTemplate: () => request<void>("/profile/overleaf-template", { method: "DELETE" }),
    listQA: (needsReview?: boolean) =>
      request<QAPair[]>(needsReview === undefined ? "/profile/qa" : `/profile/qa?needs_review=${needsReview}`),
    approveQA: (id: string) => request<QAPair>(`/profile/qa/${id}/approve`, { method: "POST" }),
    addQA: (question: string, answer: string, category?: string) =>
      request<QAPair>("/profile/qa", {
        method: "POST",
        body: JSON.stringify({ question, answer, category }),
      }),
    updateQA: (id: string, data: { question?: string; answer?: string; category?: string }) =>
      request<QAPair>(`/profile/qa/${id}`, { method: "PATCH", body: JSON.stringify(data) }),
    deleteQA: (id: string) => request<void>(`/profile/qa/${id}`, { method: "DELETE" }),
    ragStats: () => request<RAGStats>("/profile/rag/stats"),
    ragSources: () => request<RAGSources>("/profile/rag/sources"),
    deleteRagSource: (source: string) =>
      request<void>(`/profile/rag/sources/${encodeURIComponent(source)}`, { method: "DELETE" }),
    deleteAllRag: (password: string) =>
      request<void>("/profile/rag", {
        method: "DELETE",
        body: JSON.stringify({ password }),
      }),
    listResumes: () => request<SavedResume[]>("/profile/resumes"),
    createResume: (data: {
      label: string;
      target_role?: string;
      resume_text: string;
      is_default?: boolean;
    }) =>
      request<SavedResume>("/profile/resumes", {
        method: "POST",
        body: JSON.stringify(data),
      }),
    uploadSavedResume: async (params: {
      label: string;
      target_role?: string;
      is_default?: boolean;
      file: File;
    }): Promise<SavedResume> => {
      const form = new FormData();
      form.append("label", params.label);
      if (params.target_role) form.append("target_role", params.target_role);
      form.append("is_default", String(Boolean(params.is_default)));
      form.append("file", params.file);
      const res = await fetch(`${BASE}/profile/resumes/upload`, {
        method: "POST",
        headers: authHeader() as Record<string, string>,
        body: form,
      });
      if (!res.ok) {
        throw new Error(await parseErrorMessage(res));
      }
      return res.json();
    },
    updateResume: (
      id: string,
      data: { label?: string; target_role?: string; resume_text?: string; is_default?: boolean }
    ) =>
      request<SavedResume>(`/profile/resumes/${id}`, {
        method: "PATCH",
        body: JSON.stringify(data),
      }),
    deleteResume: (id: string) =>
      request<void>(`/profile/resumes/${id}`, { method: "DELETE" }),
    rankResumes: (jobTitle: string, jobDescription: string) =>
      request<ResumeRankPreviewResponse>("/profile/resumes/rank", {
        method: "POST",
        body: JSON.stringify({ job_title: jobTitle, job_description: jobDescription }),
      }),
  },

  chat: {
    send: (message: string) =>
      request<ChatResponse>("/chat/", { method: "POST", body: JSON.stringify({ message }) }),
  },

  extension: {
    info: () => request<{ available: boolean; size_bytes?: number; built_at?: number }>("/extension/info"),
    downloadUrl: `${BASE}/extension/download`,
  },

  settings: {
    getLLM: () => request<LLMSettingsResponse>("/settings/llm"),
    saveLLM: (provider: string, apiKey?: string, modelName?: string, apiKeys?: string[]) =>
      request<LLMSettingsResponse>("/settings/llm", {
        method: "PUT",
        body: JSON.stringify({
          provider,
          api_key: apiKey || undefined,
          api_keys: apiKeys && apiKeys.length > 0 ? apiKeys : undefined,
          model_name: modelName || undefined,
        }),
      }),
    addLLMKey: (apiKey: string) =>
      request<LLMSettingsResponse>("/settings/llm/keys", {
        method: "POST",
        body: JSON.stringify({ api_key: apiKey }),
      }),
    deleteLLMKey: (index: number) =>
      request<LLMSettingsResponse>(`/settings/llm/keys/${index}`, {
        method: "DELETE",
      }),
    /** One tiny call per saved key; for Gemini, switches to a working free-tier model if needed. */
    testLLM: (modelName?: string, autoSwitch = true) =>
      request<LLMTestResult>("/settings/llm/test", {
        method: "POST",
        body: JSON.stringify({ model_name: modelName || undefined, auto_switch: autoSwitch }),
      }),
    getModels: (provider: string) =>
      request<{ provider: string; models: AvailableModelOption[]; source: string }>(
        `/settings/models?provider=${encodeURIComponent(provider)}`
      ),

    getSerpApi: () => request<{ configured: boolean; api_key_hint: string }>("/settings/serpapi"),
    saveSerpApi: (apiKey: string) =>
      request<{ configured: boolean; api_key_hint: string }>("/settings/serpapi", {
        method: "PUT",
        body: JSON.stringify({ api_key: apiKey }),
      }),
    deleteSerpApi: () => request<{ deleted: boolean }>("/settings/serpapi", { method: "DELETE" }),

    getLinkedInCookie: () =>
      request<{ configured: boolean; hint: string }>("/settings/linkedin-cookie"),
    saveLinkedInCookie: (liAt: string) =>
      request<{ configured: boolean; hint: string }>("/settings/linkedin-cookie", {
        method: "PUT",
        body: JSON.stringify({ li_at: liAt }),
      }),
    deleteLinkedInCookie: () =>
      request<{ deleted: boolean }>("/settings/linkedin-cookie", { method: "DELETE" }),

    getAccioJobsToken: () =>
      request<{ configured: boolean; hint: string }>("/settings/acciojobs-token"),
    saveAccioJobsToken: (token: string) =>
      request<{ configured: boolean; hint: string }>("/settings/acciojobs-token", {
        method: "PUT",
        body: JSON.stringify({ token }),
      }),
    deleteAccioJobsToken: () =>
      request<{ deleted: boolean }>("/settings/acciojobs-token", { method: "DELETE" }),

    getWellfoundToken: () =>
      request<{ configured: boolean; hint: string }>("/settings/wellfound-token"),
    saveWellfoundToken: (token: string) =>
      request<{ configured: boolean; hint: string }>("/settings/wellfound-token", {
        method: "PUT",
        body: JSON.stringify({ token }),
      }),
    deleteWellfoundToken: () =>
      request<{ deleted: boolean }>("/settings/wellfound-token", { method: "DELETE" }),

    getTelegram: () =>
      request<{ configured: boolean; chat_id: string; bot_token_hint: string }>("/settings/telegram"),
    saveTelegram: (botToken: string, chatId: string) =>
      request<{ configured: boolean; chat_id: string; bot_token_hint: string }>("/settings/telegram", {
        method: "PUT",
        body: JSON.stringify({ bot_token: botToken, chat_id: chatId }),
      }),
    deleteTelegram: () =>
      request<{ deleted: boolean }>("/settings/telegram", { method: "DELETE" }),
    verify: (integration: "serpapi" | "linkedin" | "wellfound" | "acciojobs" | "telegram") =>
      request<{ ok: boolean; status: string; detail: string }>(`/settings/verify/${integration}`, { method: "POST" }),
  },

  history: {
    /** slim=true leaves out ai_answers (large); load them with get(id). */
    list: (limit = 20, offset = 0, slim = false) =>
      request<Application[]>(`/history?limit=${limit}&offset=${offset}${slim ? "&slim=true" : ""}`),
    get: (id: string) => request<Application>(`/history/${id}`),
  },

  jobs: {
    getCareerCatalog: () => request<CareerCatalogResponse>("/jobs/career-catalog"),
    getConfig: () => request<JobSearchConfig>("/jobs/config"),
    saveConfig: (data: Partial<JobSearchConfig>) =>
      request<JobSearchConfig>("/jobs/config", { method: "PUT", body: JSON.stringify(data) }),
    getQueue: (status?: string, limit = 50, matchConfigLocation = false) =>
      request<QueuedJobItem[]>(
        `/jobs/queue?limit=${limit}${status ? `&status=${status}` : ""}${matchConfigLocation ? "&match_config_location=true" : ""}`
      ),
    /** One page of jobs, filtered and sorted on the server (slim rows, no full description). */
    getQueuePage: (p: QueuePageParams = {}) => {
      const qs = new URLSearchParams();
      qs.set("status", p.status ?? "queued");
      qs.set("match_config_location", String(p.matchConfigLocation ?? true));
      if (p.q) qs.set("q", p.q);
      if (p.source) qs.set("source", p.source);
      if (p.location) qs.set("location", p.location);
      if (p.verdict) qs.set("verdict", p.verdict);
      qs.set("level", p.level ?? "__config__");
      qs.set("order", p.order ?? "best");
      qs.set("offset", String(p.offset ?? 0));
      qs.set("limit", String(p.limit ?? 20));
      return request<QueuePage>(`/jobs/queue/page?${qs.toString()}`);
    },
    /** Sync only status/score fields for already-cached job IDs. */
    syncStatuses: (ids: string[]) =>
      request<{
        statuses: Record<
          string,
          {
            status: string;
            apply_step: string | null;
            error_message: string | null;
            match_score: number | null;
            match_verdict: string | null;
            match_reason: string | null;
          }
        >;
      }>("/jobs/queue/statuses", {
        method: "POST",
        body: JSON.stringify({ ids }),
      }),
    /** One job with its full description. */
    getJob: (id: string) => request<QueuedJobItem>(`/jobs/queue/${id}`),
    getStats: () => request<QueueStats>("/jobs/queue/stats"),
    getDashboard: () => request<DashboardSummary>("/jobs/dashboard"),
    markDone: (id: string) => request<void>(`/jobs/queue/${id}/done`, { method: "POST" }),
    markFailed: (id: string, reason?: string) =>
      request<void>(`/jobs/queue/${id}/failed?reason=${encodeURIComponent(reason ?? "Manually failed")}`, { method: "POST" }),
    markPaused: (id: string, blockedFields: string[], error?: string) =>
      request<void>(`/jobs/queue/${id}/paused`, {
        method: "POST",
        body: JSON.stringify({ blocked_fields: blockedFields, error_message: error }),
      }),
    retryJob: (id: string) => request<void>(`/jobs/queue/${id}/retry`, { method: "POST" }),
    autoApply: (id: string) =>
      request<{ status: string; id: string; task_id: string }>(`/jobs/queue/${id}/auto-apply`, { method: "POST" }),
    autoApplyBulk: (ids: string[]) =>
      request<{
        dispatched: number;
        ids: string[];
        deferred?: number;
        deferred_ids?: string[];
        remaining_today?: number;
      }>(`/jobs/queue/auto-apply-bulk`, {
        method: "POST",
        body: JSON.stringify({ ids }),
      }),
    tailorResume: (id: string, saveToLibrary = false) =>
      request<{
        job_id: string;
        selected_source: string;
        before_score: number;
        after_score: number;
        matched_keywords: string[];
        missing_keywords?: string[];
        used_ai: boolean;
        used_overleaf_template?: boolean;
        tailored_text: string;
        tailored_tex?: string;
        saved_resume_id: string | null;
        /** Job skills you have, in the order the resume now leads with. */
        target_keywords?: string[];
        /** Skills trimmed from the Skills section because this job does not need them. */
        removed_skills?: string[];
        /** Skills or numbers the AI tried to add that are not in your resume (not added). */
        blocked_terms?: string[];
      }>(`/jobs/queue/${id}/tailor-resume?save_to_library=${saveToLibrary}`, { method: "POST" }),
    downloadTailoredPdf: async (id: string, texSource?: string, plainText?: string): Promise<Blob> => {
      const res = await fetch(`${BASE}/jobs/queue/${id}/tailor-resume/pdf`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(authHeader() as Record<string, string>),
        },
        body: JSON.stringify({ tex_source: texSource || null, plain_text: plainText || null }),
      });
      if (!res.ok) {
        throw new Error(await parseErrorMessage(res));
      }
      return res.blob();
    },
    clearQueue: (status = "done") => request<void>(`/jobs/queue/clear?status=${status}`, { method: "DELETE" }),
    clearAllQueue: () => request<{ deleted: number }>(`/jobs/queue/all`, { method: "DELETE" }),
    analyzeMatch: (id: string) => request<{ score: number; verdict: string; reason: string; missing: string[] }>(`/jobs/queue/${id}/match`, { method: "POST" }),
    deleteJob: (id: string) => request<void>(`/jobs/queue/${id}`, { method: "DELETE" }),
    bulkDeleteJobs: (ids: string[]) => request<{ deleted: number }>(`/jobs/queue`, { method: "DELETE", body: JSON.stringify({ ids }) }),
    trigger: () => request<{ task_id: string; message: string }>("/jobs/trigger", { method: "POST" }),
    getSearchStatus: () => request<SearchStatus>("/jobs/search-status"),
    scanCareers: (category?: string) =>
      request<{ task_id: string; message: string; urls: string[]; category?: string }>(
        category && category !== "All"
          ? `/jobs/scan-careers?category=${encodeURIComponent(category)}`
          : "/jobs/scan-careers",
        { method: "POST" }
      ),
    scanPosts: () => request<{ task_id: string; message: string; sources: string[]; warning?: string; serpapi_configured: boolean }>("/jobs/scan-posts", { method: "POST" }),
    getBlockedFields: () => request<BlockedFieldsResponse>("/jobs/blocked-fields"),
    resolveBlockedField: (question: string) =>
      request<{ resolved_jobs: number; unblocked_jobs: number; unblocked_job_ids?: string[] }>("/jobs/blocked-fields/resolve", {
        method: "POST",
        body: JSON.stringify({ question }),
      }),
    analyzeAts: (url: string, jobId?: string) =>
      request<ATSAnalysisResult>("/jobs/analyze-ats", {
        method: "POST",
        body: JSON.stringify({ url, job_id: jobId }),
      }),
  },

  ats: {
    check: async (params: {
      file?: File | null;
      resumeText?: string;
      jobDescription?: string;
    }): Promise<ATSScoreCheckResult> => {
      const form = new FormData();
      if (params.file) form.append("file", params.file);
      if (params.resumeText?.trim()) form.append("resume_text", params.resumeText.trim());
      if (params.jobDescription?.trim()) form.append("job_description", params.jobDescription.trim());

      const res = await fetch(`${BASE}/ats/check`, {
        method: "POST",
        body: form,
      });
      if (!res.ok) {
        throw new Error(await parseErrorMessage(res));
      }
      return res.json() as Promise<ATSScoreCheckResult>;
    },
  },

  gmail: {
    status: () =>
      request<{ connected: boolean; email: string | null; oauth_configured: boolean }>("/gmail/status"),
    authUrl: () => request<{ auth_url: string }>("/gmail/auth-url"),
    disconnect: () => request<{ disconnected: boolean }>("/gmail/disconnect", { method: "DELETE" }),
    generateDraft: (params: {
      job_id?: string;
      job_title?: string;
      company_name?: string;
      job_description?: string;
    }) =>
      request<{ to_email: string; subject: string; body: string }>("/gmail/draft/generate", {
        method: "POST",
        body: JSON.stringify(params),
      }),
    saveDraft: (params: { to_email: string; subject: string; body: string }) =>
      request<{ draft_id: string | null; gmail_email: string | null; message: string }>("/gmail/draft/save", {
        method: "POST",
        body: JSON.stringify(params),
      }),
  },
};
