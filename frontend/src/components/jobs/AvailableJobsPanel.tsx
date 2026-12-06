"use client";
import React, { useState, useEffect, useCallback, useRef } from "react";
import Link from "next/link";
import { api, JobSearchConfig, QueuedJobItem, QueueStats, BlockedFieldsResponse, SearchStatus, QueueOrder, QueuePage } from "@/lib/api";
import { Toggle } from "@/components/Toggle";
import { StatusBadge, STATUS_COLORS } from "@/components/StatusBadge";
import { ViewedFilter } from "@/components/ViewedFilter";
import { TagInput, UrlListInput, Button, AlertMessage } from "@/components/ui";
import { formatDate, toUtcMs, detectLevel, LEVEL_LABELS, LEVEL_COLORS, SOURCE_LABELS, VERDICT_STYLE, VERDICT_LABEL } from "@/lib/utils";
import { wordMatchScore } from "@/lib/jobFilters";
import { useViewedJobs } from "@/hooks/useViewedJobs";
import { MatchButton } from "@/components/jobs/MatchButton";

// Must match HOLD_PREFIX in backend/app/services/autopilot_policy.py
const AUTOPILOT_HOLD_PREFIX = "Autopilot held: ";

// Jobs per page (20 max per view). Server filters, sorts, and pages.
const PAGE_SIZE = 20;
const EMPTY_FACETS: QueuePage["facets"] = { sources: [], locations: [], levels: [], unscored: 0 };
const QUEUE_CACHE_TTL_MS = 5 * 60_000;
const QUEUE_STORAGE_KEY = "jb_queue_cache_v1";

interface CachedQueueEntry {
  items: QueuedJobItem[];
  total: number;
  facets: QueuePage["facets"];
  cachedAt: number;
}

const _queueCache = new Map<string, CachedQueueEntry>();

function _hydrateStorageCache() {
  if (typeof window === "undefined" || _queueCache.size > 0) return;
  try {
    const raw = window.localStorage.getItem(QUEUE_STORAGE_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw) as Record<string, CachedQueueEntry>;
    const now = Date.now();
    for (const [k, v] of Object.entries(parsed)) {
      if (v && Array.isArray(v.items) && now - v.cachedAt < QUEUE_CACHE_TTL_MS) {
        _queueCache.set(k, v);
      }
    }
  } catch { /* ignore */ }
}

function _persistStorageCache() {
  if (typeof window === "undefined") return;
  try {
    const obj: Record<string, CachedQueueEntry> = {};
    // Persist up to 4 most recent filter views to stay well under localStorage quota
    for (const [k, v] of Array.from(_queueCache.entries()).slice(-4)) {
      obj[k] = v;
    }
    window.localStorage.setItem(QUEUE_STORAGE_KEY, JSON.stringify(obj));
  } catch { /* ignore quota errors */ }
}

export function clearJobsPanelCache() {
  _queueCache.clear();
  if (typeof window !== "undefined") {
    try {
      window.localStorage.removeItem(QUEUE_STORAGE_KEY);
    } catch { /* ignore */ }
  }
}

/** "today", "1 day ago", "3 weeks ago" for a posted date. */
export function postedAgo(iso: string | null | undefined, now = Date.now()): string | null {
  if (!iso) return null;
  const ms = toUtcMs(iso);
  if (!ms) return null;
  const days = Math.floor((now - ms) / 86_400_000);
  if (days <= 0) return "today";
  if (days === 1) return "1 day ago";
  if (days < 14) return `${days} days ago`;
  if (days < 60) return `${Math.floor(days / 7)} weeks ago`;
  return `${Math.floor(days / 30)} months ago`;
}

/** Value that follows `value` after `ms` without changes (for the search box). */
function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

// ─── Available Jobs panel ─────────────────────────────────────────────────────

export function AvailableJobsPanel() {
  const [jobs, setJobs]           = useState<QueuedJobItem[]>([]);
  const [loading, setLoading]     = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [levelFilter, setLevelFilter]   = useState("__config__");
  const [sourceFilter, setSourceFilter] = useState("");
  const [locationFilter, setLocationFilter] = useState("");
  const [verdictFilter, setVerdictFilter] = useState("");
  const [viewedFilter, setViewedFilter]   = useState<"all" | "new" | "seen">("all");
  const [sortBy, setSortBy]       = useState<QueueOrder>("best");
  const [analyzeWorking, setAnalyzeWorking] = useState(false);
  const [selected, setSelected]   = useState<Set<string>>(new Set());
  const [working, setWorking]     = useState(false);
  const [clearing, setClearing]   = useState(false);
  const [clearConfirm, setClearConfirm] = useState(false);
  const [cfg, setCfg]             = useState<JobSearchConfig | null>(null);
  const [searchStatus, setSearchStatus] = useState<SearchStatus | null>(null);
  const [showFilters, setShowFilters] = useState(false);
  const [total, setTotal]         = useState(0);
  const [page, setPage]           = useState(1);
  const [facets, setFacets]       = useState<QueuePage["facets"]>(EMPTY_FACETS);
  const debouncedQuery = useDebounced(searchQuery.trim(), 300);
  // Ignore responses from an older filter/page set that arrive late.
  const requestSeq = useRef(0);
  const [applyingIds, setApplyingIds] = useState<Set<string>>(new Set());
  const [statusFilter, setStatusFilter] = useState<string>("queued");
  const [scanningAll, setScanningAll] = useState(false);
  const [applyNotice, setApplyNotice] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    if (!applyNotice) return;
    const t = setTimeout(() => setApplyNotice(null), 6000);
    return () => clearTimeout(t);
  }, [applyNotice]);
  const [draftModal, setDraftModal] = useState<{
    jobTitle: string;
    companyName: string;
    toEmail: string;
    subject: string;
    body: string;
    generating: boolean;
    saving: boolean;
    error: string | null;
    savedMsg: string | null;
  } | null>(null);
  const [tailorModal, setTailorModal] = useState<{
    jobId: string;
    jobTitle: string;
    companyName: string;
    selectedSource: string;
    beforeScore: number;
    afterScore: number;
    tailoredText: string;
    tailoredTex: string;
    usedOverleafTemplate: boolean;
    activeTab: "pdf" | "text" | "tex";
    pdfPreviewUrl: string | null;
    loadingPdfPreview: boolean;
    usedAi: boolean;
    targetKeywords: string[];
    removedSkills: string[];
    blockedTerms: string[];
    loading: boolean;
    saving: boolean;
    downloadingPdf: boolean;
    savedMsg: string | null;
    error: string | null;
  } | null>(null);
  const { viewedIds, markViewed } = useViewedJobs();

  const filterKey = JSON.stringify([
    statusFilter,
    debouncedQuery,
    sourceFilter,
    locationFilter,
    verdictFilter,
    levelFilter,
    sortBy,
  ]);
  const prevFilterKeyRef = useRef(filterKey);
  const cacheKey = JSON.stringify([filterKey, page]);

  const fetchPage = useCallback((offset: number) => api.jobs.getQueuePage({
    status: statusFilter,
    matchConfigLocation: statusFilter === "queued",
    q: debouncedQuery,
    source: sourceFilter,
    location: locationFilter,
    verdict: verdictFilter,
    level: levelFilter,
    order: sortBy,
    offset,
    limit: PAGE_SIZE,
  }), [statusFilter, debouncedQuery, sourceFilter, locationFilter, verdictFilter, levelFilter, sortBy]);

  const syncCachedStatuses = useCallback(async (itemsToSync: QueuedJobItem[], expectedSeq: number) => {
    if (!itemsToSync.length || typeof api.jobs.syncStatuses !== "function") return;
    try {
      const res = await api.jobs.syncStatuses(itemsToSync.map((j) => j.id));
      if (expectedSeq !== requestSeq.current) return;
      const updates = res.statuses || {};
      setJobs((prev) => {
        let removed = 0;
        const next: QueuedJobItem[] = [];
        for (const j of prev) {
          const u = updates[j.id];
          if (!u) {
            next.push(j);
            continue;
          }
          if (statusFilter && u.status !== statusFilter) {
            removed++;
            continue;
          }
          next.push({
            ...j,
            status: u.status,
            apply_step: u.apply_step,
            error_message: u.error_message,
            match_score: u.match_score ?? j.match_score,
            match_verdict: u.match_verdict ?? j.match_verdict,
            match_reason: u.match_reason ?? j.match_reason,
          });
        }
        if (removed > 0) setTotal((t) => Math.max(0, t - removed));
        const cur = _queueCache.get(cacheKey);
        if (cur) {
          _queueCache.set(cacheKey, {
            ...cur,
            items: next,
            total: Math.max(0, cur.total - removed),
            cachedAt: Date.now(),
          });
        }
        return next;
      });
    } catch { /* keep cached rows on transient sync error */ }
  }, [cacheKey, statusFilter]);

  /** Current page for the active filters: hydrates from cache + syncs statuses only when fresh. */
  const load = useCallback((forceRefresh = false, targetPage = page) => {
    const seq = ++requestSeq.current;
    const key = JSON.stringify([filterKey, targetPage]);
    _hydrateStorageCache();
    const cached = !forceRefresh ? _queueCache.get(key) : undefined;
    if (cached && Date.now() - cached.cachedAt < QUEUE_CACHE_TTL_MS) {
      setJobs(cached.items);
      setTotal(cached.total);
      setFacets(cached.facets);
      setLoading(false);
      void syncCachedStatuses(cached.items, seq);
      return;
    }

    setLoading(true);
    fetchPage((targetPage - 1) * PAGE_SIZE)
      .then((res) => {
        if (seq !== requestSeq.current) return;
        setJobs(res.items);
        setTotal(res.total);
        setFacets(res.facets);
        _queueCache.set(key, {
          items: res.items,
          total: res.total,
          facets: res.facets,
          cachedAt: Date.now(),
        });
        _persistStorageCache();
      })
      .catch(() => {})
      .finally(() => { if (seq === requestSeq.current) setLoading(false); });
  }, [fetchPage, filterKey, page, syncCachedStatuses]);

  useEffect(() => {
    if (prevFilterKeyRef.current !== filterKey) {
      prevFilterKeyRef.current = filterKey;
      setSelected(new Set());
      if (page !== 1) {
        setPage(1);
        return;
      }
    }
    load(false, page);
  }, [filterKey, page, load]);

  function goToPage(nextPage: number) {
    const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    const clamped = Math.max(1, Math.min(nextPage, totalPages));
    if (clamped === page) return;
    setSelected(new Set());
    setPage(clamped);
    if (
      typeof window !== "undefined" &&
      typeof window.scrollTo === "function" &&
      !/jsdom/i.test(window.navigator?.userAgent || "")
    ) {
      try { window.scrollTo({ top: 0, behavior: "smooth" }); } catch { /* ignore */ }
    }
  }

  // Load secondary metadata one by one after the primary job list starts/finishes
  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(async () => {
      try {
        const c = await api.jobs.getConfig();
        if (!cancelled) setCfg(c);
      } catch { /* ignore */ }
      if (cancelled) return;
      try {
        const s = await api.jobs.getSearchStatus();
        if (!cancelled) setSearchStatus(s);
      } catch { /* ignore */ }
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, []);

  /** Remove jobs from the loaded list and keep the total in step. */
  function dropJobs(ids: Set<string>) {
    setJobs((prev) => {
      const next = prev.filter((j) => !ids.has(j.id));
      const dropped = prev.length - next.length;
      setTotal((t) => Math.max(0, t - dropped));
      const cur = _queueCache.get(cacheKey);
      _queueCache.clear();
      if (cur) {
        _queueCache.set(cacheKey, {
          ...cur,
          items: next,
          total: Math.max(0, cur.total - dropped),
          cachedAt: Date.now(),
        });
      }
      _persistStorageCache();
      if (next.length === 0 && page > 1) {
        setPage((p) => Math.max(1, p - 1));
      }
      return next;
    });
  }

  async function handleScanAll() {
    setScanningAll(true);
    setApplyNotice(null);
    try {
      // trigger() searches the job boards AND the career pages in one task.
      // (Calling scanCareers() here too scanned every career page twice.)
      const [search, posts] = await Promise.allSettled([
        api.jobs.trigger(),
        api.jobs.scanPosts(),
      ]);
      if (search.status === "rejected") {
        const msg = search.reason instanceof Error ? search.reason.message : "";
        // A cooldown or a running search is not an error: the saved jobs are below.
        const isWait = /already running|search again in|searched a few minutes ago/i.test(msg);
        setApplyNotice({
          type: isWait ? "ok" : "err",
          text: msg || "Could not start the search. Check your search settings.",
        });
        if (!isWait) return;
      } else {
        setApplyNotice({
          type: "ok",
          text:
            "Searching job boards and career pages. New jobs show up here as they are found." +
            (posts.status === "fulfilled" ? " Hiring posts are included." : ""),
        });
      }
      api.jobs.getSearchStatus().then(setSearchStatus).catch(() => {});
      setTimeout(() => { load(true); }, 6000);
      setTimeout(() => { load(true); }, 18000);
    } catch (err) {
      setApplyNotice({ type: "err", text: err instanceof Error ? err.message : "Scan failed." });
    } finally {
      setScanningAll(false);
    }
  }

  const isSearchingOrEnriching = Boolean(
    searchStatus && (searchStatus.searching || searchStatus.pending_enrichment > 0)
  );

  useEffect(() => {
    if (!isSearchingOrEnriching) return;
    const timer = setInterval(() => {
      api.jobs.getSearchStatus()
        .then((status) => {
          setSearchStatus(status);
          if (!status.searching && status.pending_enrichment === 0) {
            load(true);
          }
        })
        .catch(() => {});
    }, 3000);
    return () => clearInterval(timer);
  }, [isSearchingOrEnriching]);

  const jobsRef = React.useRef(jobs);
  jobsRef.current = jobs;
  const hasApplyingJobs = jobs.some((j) => j.status === "applying");
  useEffect(() => {
    if (!hasApplyingJobs) return;
    const timer = setInterval(() => {
      void syncCachedStatuses(
        jobsRef.current.filter((j) => j.status === "applying"),
        requestSeq.current,
      );
    }, 4000);
    return () => clearInterval(timer);
  }, [hasApplyingJobs, syncCachedStatuses]);

  const configLevels   = cfg?.experience_levels ?? [];
  const configJobTypes = cfg?.job_types ?? [];
  const configKeywords = cfg?.keywords ?? [];

  const sources = facets?.sources ?? [];
  const allDetectedLevels = facets?.levels ?? [];
  const locationOptions = facets?.locations ?? [];

  // Search, source, level, location, verdict and sort run on the server.
  // "New / seen" lives in this browser only, so it filters the loaded rows.
  const visible = jobs.filter((j) =>
    viewedFilter === "all" ? true : viewedFilter === "new" ? !viewedIds.has(j.id) : viewedIds.has(j.id)
  );

  function toggleSelect(id: string) {
    setSelected((prev) => { const n = new Set(prev); n.has(id) ? n.delete(id) : n.add(id); return n; });
  }

  async function deleteSelected() {
    setWorking(true);
    try {
      await api.jobs.bulkDeleteJobs(Array.from(selected));
      dropJobs(new Set(selected));
      setSelected(new Set());
    } catch { /* ignore */ }
    setWorking(false);
  }

  async function clearAll() {
    setClearing(true);
    try {
      await api.jobs.clearAllQueue();
      _queueCache.clear();
      setJobs([]);
      setTotal(0);
      setSelected(new Set());
    } catch { /* ignore */ }
    setClearing(false);
    setClearConfirm(false);
  }

  async function analyzeAll() {
    const unscored = visible.filter((j) => !j.match_score);
    if (!unscored.length) return;
    setAnalyzeWorking(true);
    let idx = 0;
    const worker = async () => {
      while (idx < unscored.length) {
        const job = unscored[idx++];
        try {
          const r = await api.jobs.analyzeMatch(job.id);
          setJobs((prev) => prev.map((j) =>
            j.id === job.id ? { ...j, match_score: r.score, match_reason: r.reason, match_verdict: r.verdict } : j
          ));
        } catch { /* continue on error */ }
      }
    };
    await Promise.all(Array.from({ length: Math.min(3, unscored.length) }, () => worker()));
    setAnalyzeWorking(false);
  }

  const allVisibleSelected = visible.length > 0 && visible.every((j) => selected.has(j.id));

  function toggleAll() {
    if (allVisibleSelected) setSelected((p) => { const n = new Set(p); visible.forEach((j) => n.delete(j.id)); return n; });
    else setSelected((p) => { const n = new Set(p); visible.forEach((j) => n.add(j.id)); return n; });
  }

  function deferredNote(deferred?: number) {
    return deferred && deferred > 0
      ? ` Daily apply limit reached: ${deferred} job(s) stay queued for the next run.`
      : "";
  }

  async function autoApplyOne(jobId: string) {
    setApplyingIds((prev) => new Set(prev).add(jobId));
    setApplyNotice(null);
    try {
      await api.jobs.autoApply(jobId);
      dropJobs(new Set([jobId]));
      setSelected((prev) => { const n = new Set(prev); n.delete(jobId); return n; });
      setApplyNotice({ type: "ok", text: "Auto-apply started in the cloud! Track progress in the Apply Queue tab (works from mobile too)." });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to start auto-apply.";
      setApplyNotice({ type: "err", text: msg });
      if (msg.includes("Job is already")) {
        load();
      }
    } finally {
      setApplyingIds((prev) => { const n = new Set(prev); n.delete(jobId); return n; });
    }
  }

  function openAndAssist(job: QueuedJobItem) {
    window.open(job.job_url, "_blank", "noopener,noreferrer");
    setApplyNotice({
      type: "ok",
      text: "Opened in a new tab. If you have the Browser Helper installed, click AI Fill on the form to auto-fill and review.",
    });
  }

  async function autoApplySelected() {
    if (selected.size === 0) return;
    setWorking(true);
    setApplyNotice(null);
    try {
      const selectedJobs = jobs.filter((j) => selected.has(j.id) && j.status !== "applying");
      const cloudIds = selectedJobs.filter((j) => j.apply_mode !== "copilot").map((j) => j.id);
      const copilotCount = selectedJobs.length - cloudIds.length;
      if (cloudIds.length === 0) {
        setApplyNotice({
          type: "err",
          text: "Selected jobs require signing in on the job site — click Open and fill on each job.",
        });
        return;
      }
      const res = await api.jobs.autoApplyBulk(cloudIds);
      dropJobs(new Set(res.ids));
      setSelected(new Set());
      const extra = copilotCount > 0 ? ` (${copilotCount} login-site job(s) skipped. Use Open and fill on those.)` : "";
      setApplyNotice({ type: "ok", text: `Started background auto-apply for ${res.dispatched} job(s).${extra}${deferredNote(res.deferred)}` });
    } catch (err) {
      setApplyNotice({ type: "err", text: err instanceof Error ? err.message : "Bulk auto-apply failed." });
    } finally {
      setWorking(false);
    }
  }

  async function openDraftModal(job: QueuedJobItem) {
    setDraftModal({
      jobTitle: job.job_title ?? "Role",
      companyName: job.company_name ?? "",
      toEmail: "",
      subject: "",
      body: "",
      generating: true,
      saving: false,
      error: null,
      savedMsg: null,
    });
    try {
      const res = await api.gmail.generateDraft({
        job_id: job.id,
        job_title: job.job_title ?? "",
        company_name: job.company_name ?? "",
        job_description: job.description ?? job.description_snippet ?? "",
      });
      setDraftModal((m) =>
        m ? { ...m, toEmail: res.to_email, subject: res.subject, body: res.body, generating: false } : null
      );
    } catch (err) {
      setDraftModal((m) =>
        m ? { ...m, generating: false, error: err instanceof Error ? err.message : "Failed to generate draft." } : null
      );
    }
  }

  async function saveDraftToGmail() {
    if (!draftModal) return;
    setDraftModal((m) => (m ? { ...m, saving: true, error: null, savedMsg: null } : null));
    try {
      const res = await api.gmail.saveDraft({
        to_email: draftModal.toEmail,
        subject: draftModal.subject,
        body: draftModal.body,
      });
      setDraftModal((m) => (m ? { ...m, saving: false, savedMsg: res.message } : null));
    } catch (err) {
      setDraftModal((m) =>
        m ? { ...m, saving: false, error: err instanceof Error ? err.message : "Failed to save draft." } : null
      );
    }
  }

  async function openTailorModal(job: QueuedJobItem) {
    setTailorModal({
      jobId: job.id,
      jobTitle: job.job_title ?? "Role",
      companyName: job.company_name ?? "",
      selectedSource: "",
      beforeScore: 0,
      afterScore: 0,
      tailoredText: "",
      tailoredTex: "",
      usedOverleafTemplate: false,
      activeTab: "pdf",
      pdfPreviewUrl: null,
      loadingPdfPreview: false,
      usedAi: false,
      targetKeywords: [],
      removedSkills: [],
      blockedTerms: [],
      loading: true,
      saving: false,
      downloadingPdf: false,
      savedMsg: null,
      error: null,
    });
    try {
      const res = await api.jobs.tailorResume(job.id, false);
      setTailorModal((m) =>
        m
          ? {
              ...m,
              selectedSource: res.selected_source,
              beforeScore: res.before_score,
              afterScore: res.after_score,
              tailoredText: res.tailored_text,
              tailoredTex: res.tailored_tex ?? "",
              usedOverleafTemplate: Boolean(res.used_overleaf_template),
              activeTab: "pdf",
              loadingPdfPreview: true,
              usedAi: res.used_ai,
              targetKeywords: res.target_keywords ?? [],
              removedSkills: res.removed_skills ?? [],
              blockedTerms: res.blocked_terms ?? [],
              loading: false,
            }
          : null
      );
      api.jobs
        .downloadTailoredPdf(job.id, res.tailored_tex ?? "", res.tailored_text)
        .then((blob) => {
          const url = URL.createObjectURL(blob);
          setTailorModal((m) => {
            if (!m) {
              URL.revokeObjectURL(url);
              return null;
            }
            if (m.pdfPreviewUrl) URL.revokeObjectURL(m.pdfPreviewUrl);
            return { ...m, pdfPreviewUrl: url, loadingPdfPreview: false };
          });
        })
        .catch(() => {
          setTailorModal((m) => (m ? { ...m, loadingPdfPreview: false, activeTab: "text" } : null));
        });
    } catch (err) {
      setTailorModal((m) =>
        m ? { ...m, loading: false, error: err instanceof Error ? err.message : "Failed to tailor resume." } : null
      );
    }
  }

  function downloadTailoredTex() {
    if (!tailorModal?.tailoredTex) return;
    const blob = new Blob([tailorModal.tailoredTex], { type: "application/x-tex;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const slug = `${tailorModal.companyName || "resume"}_${tailorModal.jobTitle || "tailored"}`
      .replace(/[^a-zA-Z0-9_-]+/g, "_")
      .slice(0, 60);
    a.href = url;
    a.download = `${slug}.tex`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function downloadTailoredPdf() {
    if (!tailorModal) return;
    setTailorModal((m) => (m ? { ...m, downloadingPdf: true, error: null } : null));
    try {
      const blob = await api.jobs.downloadTailoredPdf(
        tailorModal.jobId,
        tailorModal.tailoredTex,
        tailorModal.tailoredText
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const slug = `${tailorModal.companyName || "resume"}_${tailorModal.jobTitle || "tailored"}`
        .replace(/[^a-zA-Z0-9_-]+/g, "_")
        .slice(0, 60);
      a.href = url;
      a.download = `${slug}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setTailorModal((m) =>
        m ? { ...m, error: err instanceof Error ? err.message : "Failed to generate PDF." } : null
      );
    } finally {
      setTailorModal((m) => (m ? { ...m, downloadingPdf: false } : null));
    }
  }

  async function saveTailoredResume() {
    if (!tailorModal) return;
    setTailorModal((m) => (m ? { ...m, saving: true, error: null, savedMsg: null } : null));
    try {
      await api.jobs.tailorResume(tailorModal.jobId, true);
      setTailorModal((m) =>
        m ? { ...m, saving: false, savedMsg: "Saved to My Resumes! Auto-Apply will pick the best match automatically." } : null
      );
    } catch (err) {
      setTailorModal((m) =>
        m ? { ...m, saving: false, error: err instanceof Error ? err.message : "Failed to save resume." } : null
      );
    }
  }

  const newCount = jobs.filter((j) => !viewedIds.has(j.id)).length;
  const activeFilterCount =
    (levelFilter !== "__config__" && levelFilter !== "" ? 1 : 0) +
    (sourceFilter ? 1 : 0) +
    (locationFilter ? 1 : 0) +
    (verdictFilter ? 1 : 0) +
    (viewedFilter !== "all" ? 1 : 0) +
    (sortBy !== "newest" ? 1 : 0);

  return (
    <div>
      {/* Live background search status banner */}
      {isSearchingOrEnriching && searchStatus && (
        <div className="flex items-center justify-between gap-3 mb-3 px-3.5 py-2.5 bg-indigo-50 border border-indigo-200 rounded-control text-xs text-indigo-800">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-full bg-indigo-600 animate-pulse" />
            <span>
              <strong>Background search active</strong>
              {searchStatus.searching
                ? ` — scanning ${searchStatus.platforms.length || 1} platform(s)…`
                : ""}
              {searchStatus.pending_enrichment > 0
                ? ` (${searchStatus.pending_enrichment} job${searchStatus.pending_enrichment === 1 ? "" : "s"} enriching & ranking)`
                : ""}
            </span>
          </div>
          <span className="text-[11px] text-indigo-600 font-medium">Auto-refreshing</span>
        </div>
      )}

      {/* Minimal status + Scan bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3 pb-3 border-b border-gray-100">
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
          {[
            { value: "queued", label: "To apply" },
            { value: "applying", label: "In progress" },
            { value: "done", label: "Applied" },
            { value: "paused", label: "Paused" },
            { value: "failed", label: "Failed" },
            { value: "", label: "All" },
          ].map(({ value, label }) => (
            <button
              key={label}
              type="button"
              onClick={() => setStatusFilter(value)}
              className={`h-9 px-3.5 rounded-full text-sm font-medium whitespace-nowrap transition-colors border ${
                statusFilter === value
                  ? "bg-ink text-white border-ink"
                  : "bg-surface text-ink-2 border-line hover:border-line-2"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <Button size="sm" onClick={handleScanAll} loading={scanningAll} loadingText="Scanning…">
          Search now
        </Button>
      </div>

      {/* Minimal primary search + Filters toggle bar */}
      <div className="flex items-center gap-2 mb-3">
        <input
          type="text"
          placeholder="Search jobs, companies, skills…"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          aria-label="Search jobs"
          className="flex-1 min-w-0 h-11 border border-line-2 rounded-control px-3.5 text-sm bg-surface"
        />
        <button
          type="button"
          onClick={() => setShowFilters((s) => !s)}
          aria-expanded={showFilters}
          className={`inline-flex items-center gap-1.5 h-11 px-3.5 rounded-control border text-sm font-semibold whitespace-nowrap transition-colors ${
            showFilters || activeFilterCount > 0
              ? "bg-fern-soft border-fern/40 text-fern-hover"
              : "bg-surface border-line-2 text-ink hover:bg-surface-2"
          }`}
        >
          <span>Filters{activeFilterCount > 0 ? ` (${activeFilterCount})` : ""}</span>
          <span className="text-[10px]">{showFilters ? "▲" : "▼"}</span>
        </button>
        <button
          type="button"
          onClick={() => load(true)}
          title="Refresh jobs"
          aria-label="Refresh jobs"
          className="h-11 w-11 inline-flex items-center justify-center text-ink-2 hover:text-fern border border-line-2 bg-surface rounded-control"
        >
          <svg viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <path d="M16 10a6 6 0 1 1-1.8-4.3M16 4v3.5h-3.5" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </div>

      {/* Collapsible filter & utility drawer (progressive disclosure) */}
      {showFilters && (
        <div className="mb-4 p-3.5 bg-gray-50/90 border border-gray-200 rounded-control space-y-3">
          {cfg && (configLevels.length > 0 || configJobTypes.length > 0 || configKeywords.length > 0) && (
            <div className="flex items-center gap-2 flex-wrap text-xs text-blue-700 bg-blue-50 border border-blue-200 rounded-lg px-2.5 py-1.5">
              <span className="font-medium">Active config:</span>
              {configKeywords.length > 0 && <span><strong>{configKeywords.slice(0, 3).join(", ")}{configKeywords.length > 3 ? "…" : ""}</strong></span>}
              {configLevels.length > 0 && <span>· {configLevels.join(", ")}</span>}
              {configJobTypes.length > 0 && <span>· {configJobTypes.join(", ")}</span>}
            </div>
          )}

          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
            <select value={levelFilter} onChange={(e) => setLevelFilter(e.target.value)}
              className="border border-gray-300 rounded-lg px-2.5 py-1.5 text-xs bg-white">
              <option value="__config__">
                {configLevels.length > 0 ? `My levels (${configLevels.join(", ")})` : "All levels"}
              </option>
              <option value="">All levels</option>
              {allDetectedLevels.map((l) => <option key={l} value={l}>{LEVEL_LABELS[l] ?? l}</option>)}
            </select>

            <select value={sourceFilter} onChange={(e) => setSourceFilter(e.target.value)}
              className="border border-gray-300 rounded-lg px-2.5 py-1.5 text-xs bg-white">
              <option value="">All sources</option>
              {sources.map((s) => <option key={s} value={s}>{SOURCE_LABELS[s] ?? s}</option>)}
            </select>

            <select value={locationFilter} onChange={(e) => setLocationFilter(e.target.value)}
              className="border border-gray-300 rounded-lg px-2.5 py-1.5 text-xs bg-white">
              <option value="">All locations</option>
              {locationOptions.map((l) => <option key={l} value={l}>{l}</option>)}
            </select>

            <select value={verdictFilter} onChange={(e) => setVerdictFilter(e.target.value)}
              className="border border-gray-300 rounded-lg px-2.5 py-1.5 text-xs bg-white">
              <option value="">All AI scores</option>
              <option value="apply">✓ Apply</option>
              <option value="maybe">~ Maybe</option>
              <option value="skip">✗ Skip</option>
            </select>

            <select value={sortBy} onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
              className="border border-gray-300 rounded-lg px-2.5 py-1.5 text-xs bg-white">
              <option value="best">Best match</option>
              <option value="newest">Newest first</option>
              <option value="score">AI match score</option>
              <option value="salary">Highest salary</option>
            </select>

            <ViewedFilter value={viewedFilter} onChange={setViewedFilter} newCount={newCount} />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-gray-200 text-xs">
            <span className="text-gray-500">{total} matching {total === 1 ? "job" : "jobs"}</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setLevelFilter("__config__");
                  setSourceFilter("");
                  setLocationFilter("");
                  setVerdictFilter("");
                  setViewedFilter("all");
                  setSortBy("best");
                  setSearchQuery("");
                }}
                className="text-gray-600 hover:text-gray-900 underline"
              >
                Reset
              </button>
              <button onClick={analyzeAll} disabled={analyzeWorking || visible.filter((j) => !j.match_score).length === 0}
                className="text-blue-600 hover:text-blue-800 border border-blue-200 bg-white rounded-lg px-2.5 py-1 disabled:opacity-40 whitespace-nowrap">
                {analyzeWorking ? "Analyzing…" : `AI Score All (${visible.filter((j) => !j.match_score).length})`}
              </button>
              {clearConfirm ? (
                <span className="flex items-center gap-1.5">
                  <span className="text-red-700">Delete all?</span>
                  <button onClick={clearAll} disabled={clearing} className="text-red-600 hover:underline font-medium disabled:opacity-50">{clearing ? "…" : "Yes"}</button>
                  <button onClick={() => setClearConfirm(false)} className="text-gray-400 hover:underline">No</button>
                </span>
              ) : (
                <button onClick={() => setClearConfirm(true)} disabled={jobs.length === 0}
                  className="text-red-600 hover:text-red-800 border border-red-200 bg-white rounded-lg px-2.5 py-1 disabled:opacity-40">
                  Clear All
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Bulk bar */}
      {applyNotice && (
        <div className="mb-3">
          <AlertMessage msg={applyNotice} onDismiss={() => setApplyNotice(null)} />
        </div>
      )}

      {selected.size > 0 && (
        <div className="sticky bottom-[calc(var(--tabbar-h)+env(safe-area-inset-bottom)+0.5rem)] md:bottom-4 z-30 shadow-lg flex flex-wrap items-center gap-2 bg-ink text-white rounded-panel px-4 py-3 mb-3">
          <span className="text-sm font-semibold mr-auto">{selected.size} selected</span>
          <button onClick={() => setSelected(new Set())} className="h-9 px-3 text-sm font-medium text-white/80 hover:text-white">
            Clear
          </button>
          <button onClick={deleteSelected} disabled={working}
            className="h-9 px-3 rounded-control border border-white/30 text-sm font-semibold hover:bg-white/10 disabled:opacity-50">
            {working ? "…" : "Remove"}
          </button>
          <button onClick={autoApplySelected} disabled={working}
            className="h-9 px-4 rounded-control bg-fern text-white text-sm font-semibold hover:bg-fern-hover disabled:opacity-50">
            {working ? "…" : "Auto-apply"}
          </button>
        </div>
      )}

      {loading && (
        <div className="divide-y divide-gray-100" aria-busy="true" aria-label="Loading jobs">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="py-4 px-1 animate-pulse space-y-2.5">
              <div className="flex items-center justify-between gap-3">
                <div className="h-4 bg-gray-200 rounded w-2/5" />
                <div className="h-5 bg-gray-100 rounded-full w-20" />
              </div>
              <div className="h-3 bg-gray-100 rounded w-1/3" />
              <div className="h-3 bg-gray-100 rounded w-4/5" />
              <div className="flex gap-2 pt-1">
                <div className="h-7 bg-gray-200 rounded-lg w-24" />
                <div className="h-7 bg-gray-100 rounded-lg w-24" />
              </div>
            </div>
          ))}
        </div>
      )}
      {!loading && visible.length === 0 && (
        <p className="text-gray-400 text-sm py-6">
          {total > 0 || debouncedQuery || sourceFilter || locationFilter || verdictFilter ? "No jobs match these filters. Clear the search or reset the filters." : "No jobs yet. Click Search now, or choose what to look for in Search settings."}
        </p>
      )}

      <div className="divide-y divide-gray-100">
        {visible.length > 0 && (() => {
          const eligibleCloud = visible.filter(
            (j) => j.status !== "applying" && j.status !== "done" && j.apply_mode !== "copilot"
          );
          const batchIds = eligibleCloud.slice(0, 25).map((j) => j.id);
          const showBulkApply = statusFilter !== "applying" && statusFilter !== "done" && batchIds.length > 0;
          return (
            <div className="flex items-center justify-between gap-2 py-2.5 px-1 text-sm">
              <label className="inline-flex items-center gap-2 font-medium text-gray-700">
                <input type="checkbox" checked={allVisibleSelected} onChange={toggleAll} className="rounded border-gray-300" />
                <span>Select all ({visible.length})</span>
              </label>
              {showBulkApply && (
                <button
                  type="button"
                  disabled={working}
                  onClick={async () => {
                    setWorking(true);
                    setApplyNotice(null);
                    try {
                      const res = await api.jobs.autoApplyBulk(batchIds);
                      dropJobs(new Set(res.ids));
                      setSelected(new Set());
                      const skipped = visible.length - eligibleCloud.length;
                      const skipNote = skipped > 0 ? ` (${skipped} login-site/in-progress skipped)` : "";
                      if (res.dispatched === 0 && (res.deferred ?? 0) > 0) {
                        setApplyNotice({
                          type: "err",
                          text: `Daily apply limit reached (${res.deferred} job(s) stay queued for the next run).`,
                        });
                      } else {
                        setApplyNotice({
                          type: "ok",
                          text: `Started cloud auto-apply for ${res.dispatched} job(s).${skipNote}${deferredNote(res.deferred)}`,
                        });
                      }
                    } catch (err) {
                      setApplyNotice({ type: "err", text: err instanceof Error ? err.message : "Apply all failed." });
                    } finally {
                      setWorking(false);
                    }
                  }}
                  className="h-9 px-3 rounded-control bg-fern text-white text-sm font-semibold hover:bg-fern-hover disabled:opacity-50"
                >
                  {working ? "Starting…" : `Auto-apply these ${batchIds.length}`}
                </button>
              )}
            </div>
          );
        })()}
        {visible.map((job) => {
          const level      = job.level ?? detectLevel(job.job_title, job.experience_years);
          const isSelected = selected.has(job.id);
          const isViewed   = viewedIds.has(job.id);
          const isApplying = applyingIds.has(job.id);
          const topSkills  = (job.skills ?? []).slice(0, 6);

          const heldNote = job.error_message?.startsWith(AUTOPILOT_HOLD_PREFIX)
            ? job.error_message.slice(AUTOPILOT_HOLD_PREFIX.length)
            : null;

          return (
            <div
              key={job.id}
              className={`grid grid-cols-[auto_1fr_auto] sm:grid-cols-[auto_1fr_auto_auto] gap-x-3 gap-y-3 py-4 px-1 ${
                isSelected ? "bg-fern-soft/40" : ""
              }`}
            >
              <input
                type="checkbox"
                checked={isSelected}
                onChange={() => toggleSelect(job.id)}
                aria-label={`Select ${job.job_title ?? "job"}`}
                className="h-4 w-4 mt-1 rounded border-gray-300"
              />

              {/* What the job is */}
              <div className="min-w-0">
                <a
                  href={job.job_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() => markViewed(job.id)}
                  className={`block font-semibold text-[15px] leading-snug hover:text-fern hover:underline underline-offset-2 line-clamp-2 ${
                    isViewed ? "text-muted" : "text-ink"
                  }`}
                >
                  {!isViewed && (
                    <span className="inline-block w-2 h-2 bg-fern rounded-full mr-2 align-middle" aria-label="New" />
                  )}
                  {job.job_title ?? "Untitled role"}
                </a>
                <p className="text-sm text-ink-2 mt-0.5 truncate">
                  {job.company_name ?? "Unknown company"}
                  {job.location && <span className="text-muted">{`, ${job.location}`}</span>}
                </p>
                {postedAgo(job.posted_at) && (
                  <p className="text-xs text-muted mt-0.5">Posted {postedAgo(job.posted_at)}</p>
                )}
                <div className="flex flex-wrap items-center gap-1.5 mt-2">
                  {job.salary_text && (
                    <span className="text-sm font-semibold text-ink mr-1">{job.salary_text}</span>
                  )}
                  {level !== "other" && (
                    <span className={`text-xs px-1.5 py-0.5 rounded-control font-medium ${LEVEL_COLORS[level]}`}>
                      {LEVEL_LABELS[level]}
                    </span>
                  )}
                  {job.experience_years && (
                    <span className="text-xs px-1.5 py-0.5 rounded-control bg-surface-2 text-ink-2">{job.experience_years}</span>
                  )}
                  {job.job_type && (
                    <span className="text-xs px-1.5 py-0.5 rounded-control bg-surface-2 text-ink-2 capitalize">{job.job_type}</span>
                  )}
                  {job.status !== "queued" && <StatusBadge status={job.status} />}
                </div>
                {topSkills.length > 0 && (
                  <p className="text-xs text-muted mt-2 line-clamp-1">
                    {topSkills.join(", ")}
                    {(job.skills?.length ?? 0) > 6 && ` and ${(job.skills?.length ?? 0) - 6} more`}
                  </p>
                )}
                {job.match_reason && (
                  <p className="text-sm text-ink-2 mt-2 leading-snug max-w-[70ch]">{job.match_reason}</p>
                )}
                {heldNote && (
                  <p className="text-sm text-marigold-ink bg-marigold-soft border-l-4 border-marigold rounded-control px-3 py-2 mt-2 leading-snug max-w-[70ch]">
                    <span className="font-semibold">Needs you:</span> {heldNote}
                  </p>
                )}
              </div>

              <button
                type="button"
                onClick={() => api.jobs.deleteJob(job.id).then(() => dropJobs(new Set([job.id])))}
                aria-label={`Remove ${job.job_title ?? "job"}`}
                className="sm:order-last h-8 w-8 -mt-1 inline-flex items-center justify-center rounded-control text-muted hover:text-rose-700 hover:bg-rose-50"
              >
                <svg viewBox="0 0 20 20" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
                  <path d="M5 5l10 10M15 5L5 15" strokeLinecap="round" />
                </svg>
              </button>

              {/* What you can do — below the details on phones, a right column on desktop */}
              <div className="col-start-2 col-span-2 sm:col-start-auto sm:col-span-1 flex flex-col gap-2 sm:items-end sm:w-44">
                <div className="flex items-center gap-2 sm:justify-end">
                  {job.match_verdict ? (
                    <span className={`text-xs px-2 py-0.5 rounded-control border font-semibold whitespace-nowrap ${VERDICT_STYLE[job.match_verdict] ?? "bg-surface-2 text-ink-2 border-line"}`}>
                      {VERDICT_LABEL[job.match_verdict] ?? job.match_verdict} {job.match_score}/5
                    </span>
                  ) : (
                    <>
                      <MatchButton jobId={job.id} onResult={(result) => {
                        setJobs((prev) => prev.map((j) =>
                          j.id === job.id
                            ? { ...j, match_score: result.score, match_reason: result.reason, match_verdict: result.verdict }
                            : j
                        ));
                      }} />
                      {configKeywords.length > 0 && (() => {
                        const ws = Math.round(wordMatchScore(job.job_title, configKeywords) * 100);
                        return ws > 0 ? <span className="text-xs text-muted">{ws}% keywords</span> : null;
                      })()}
                    </>
                  )}
                </div>

                {job.status === "done" ? (
                  <Link
                    href="/history"
                    className="h-10 px-4 inline-flex items-center justify-center rounded-control bg-fern-soft text-fern-hover text-sm font-semibold hover:bg-fern-soft/70 sm:w-full"
                  >
                    See application
                  </Link>
                ) : job.status === "applying" ? (
                  <div className="sm:w-full rounded-control border border-indigo-200 bg-indigo-50 px-3 py-2 text-center">
                    <span className="text-xs font-semibold text-indigo-700 block">In progress</span>
                    {job.error_message && (
                      <span className="text-[11px] text-indigo-600 block mt-0.5 truncate" title={job.error_message}>
                        {job.error_message}
                      </span>
                    )}
                  </div>
                ) : job.status === "paused" || job.status === "failed" ? (
                  <button
                    type="button"
                    onClick={() => api.jobs.retryJob(job.id).then(() => { clearJobsPanelCache(); load(true); }).catch(() => {})}
                    className="h-10 px-4 inline-flex items-center justify-center rounded-control bg-marigold-soft text-marigold-ink border border-marigold/50 text-sm font-semibold hover:bg-marigold-soft/70 sm:w-full"
                  >
                    Try again
                  </button>
                ) : job.apply_mode === "copilot" ? (
                  <button
                    type="button"
                    onClick={() => openAndAssist(job)}
                    className="h-10 px-4 inline-flex items-center justify-center rounded-control border border-fern text-fern-hover text-sm font-semibold hover:bg-fern-soft sm:w-full"
                  >
                    Open and fill
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => autoApplyOne(job.id)}
                    disabled={isApplying}
                    className="h-10 px-4 inline-flex items-center justify-center rounded-control bg-fern text-white text-sm font-semibold hover:bg-fern-hover disabled:opacity-50 sm:w-full"
                  >
                    {isApplying ? "Starting…" : "Auto-apply"}
                  </button>
                )}

                <div className="flex items-center gap-4 sm:justify-end text-sm">
                  <button type="button" onClick={() => openTailorModal(job)} className="font-medium text-ink-2 hover:text-fern underline-offset-4 hover:underline">
                    Tailor resume
                  </button>
                  <button type="button" onClick={() => openDraftModal(job)} className="font-medium text-ink-2 hover:text-fern underline-offset-4 hover:underline">
                    Draft email
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Pagination: max 20 jobs per page */}
      {jobs.length > 0 && (() => {
        const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
        const startIdx = (page - 1) * PAGE_SIZE + 1;
        const endIdx = Math.min(total, (page - 1) * PAGE_SIZE + jobs.length);
        return (
          <div className="flex flex-col sm:flex-row items-center justify-between gap-3 pt-4 mt-2 border-t border-gray-100 text-sm text-gray-600">
            <span>
              Showing <strong>{startIdx}–{endIdx}</strong> of <strong>{total}</strong>
            </span>
            {totalPages > 1 && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => goToPage(page - 1)}
                  disabled={loading || page <= 1}
                  className="h-9 px-3.5 rounded-control border border-line-2 bg-surface text-ink font-semibold hover:bg-surface-2 disabled:opacity-40"
                >
                  Previous
                </button>
                <span className="px-2 text-xs sm:text-sm font-medium text-ink-2">
                  Page <strong>{page}</strong> of <strong>{totalPages}</strong>
                </span>
                <button
                  type="button"
                  onClick={() => goToPage(page + 1)}
                  disabled={loading || page >= totalPages}
                  className="h-9 px-3.5 rounded-control border border-line-2 bg-surface text-ink font-semibold hover:bg-surface-2 disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            )}
          </div>
        );
      })()}

      {/* HR Email Draft Modal */}
      {draftModal && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white rounded-panel border border-gray-200 shadow-xl w-full max-w-lg p-5 space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="font-display font-semibold text-base text-ink">
                  Draft HR Email — {draftModal.jobTitle}
                </h3>
                {draftModal.companyName && (
                  <p className="text-xs text-gray-500">{draftModal.companyName}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setDraftModal(null)}
                className="text-gray-400 hover:text-gray-600 text-lg leading-none"
              >
                ✕
              </button>
            </div>

            {draftModal.generating ? (
              <p className="text-sm text-gray-500 py-6 text-center">Generating tailored HR outreach draft…</p>
            ) : (
              <div className="space-y-3">
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">
                    HR / Recruiter Email (optional — leave blank to fill in Gmail)
                  </label>
                  <input
                    type="email"
                    value={draftModal.toEmail}
                    onChange={(e) => setDraftModal((m) => (m ? { ...m, toEmail: e.target.value } : null))}
                    placeholder="careers@company.com"
                    className="w-full border border-gray-300 rounded-lg px-3 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">Subject</label>
                  <input
                    type="text"
                    value={draftModal.subject}
                    onChange={(e) => setDraftModal((m) => (m ? { ...m, subject: e.target.value } : null))}
                    className="w-full border border-gray-300 rounded-lg px-3 py-1.5 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">Body</label>
                  <textarea
                    rows={7}
                    value={draftModal.body}
                    onChange={(e) => setDraftModal((m) => (m ? { ...m, body: e.target.value } : null))}
                    className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm"
                  />
                </div>

                {draftModal.error && (
                  <p className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg p-2.5">
                    {draftModal.error}
                  </p>
                )}
                {draftModal.savedMsg && (
                  <p className="text-xs text-green-700 bg-green-50 border border-green-200 rounded-lg p-2.5">
                    {draftModal.savedMsg}
                  </p>
                )}

                <div className="flex items-center justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setDraftModal(null)}
                    className="px-3 py-1.5 rounded-lg border border-gray-300 text-xs font-medium text-gray-700 hover:bg-gray-50"
                  >
                    Close
                  </button>
                  <button
                    type="button"
                    onClick={saveDraftToGmail}
                    disabled={draftModal.saving || !draftModal.subject.trim() || !draftModal.body.trim()}
                    className="px-4 py-1.5 rounded-lg bg-fern text-white text-xs font-semibold hover:bg-fern-hover disabled:opacity-50"
                  >
                    {draftModal.saving ? "Saving…" : "Save to Gmail Drafts"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Tailored Resume Modal */}
      {tailorModal && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white rounded-panel border border-gray-200 shadow-xl w-full max-w-2xl p-5 space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="font-display font-semibold text-base text-ink">
                  Job-Specific Resume — {tailorModal.jobTitle}
                </h3>
                {tailorModal.companyName && (
                  <p className="text-xs text-gray-500">{tailorModal.companyName}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => setTailorModal(null)}
                className="text-gray-400 hover:text-gray-600 text-lg leading-none"
              >
                ✕
              </button>
            </div>

            {tailorModal.loading ? (
              <p className="text-sm text-gray-500 py-8 text-center">
                Selecting best base resume &amp; tailoring for this job description…
              </p>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="px-2.5 py-1 rounded-full bg-gray-100 text-gray-700">
                      Source: <strong>{tailorModal.selectedSource || "Profile Resume"}</strong>
                    </span>
                    <span className="px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-700 font-semibold">
                      ATS Match: {tailorModal.beforeScore}% → {tailorModal.afterScore}%
                    </span>
                    <span className="px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-700 font-medium">
                      {tailorModal.usedOverleafTemplate ? "Your Overleaf .tex" : "Overleaf Format"}
                    </span>
                  </div>
                </div>
                {(tailorModal.targetKeywords.length > 0 || tailorModal.removedSkills.length > 0 || tailorModal.blockedTerms.length > 0) && (
                  <dl className="grid gap-2 text-sm">
                    {tailorModal.targetKeywords.length > 0 && (
                      <div className="flex flex-wrap gap-x-2 gap-y-1">
                        <dt className="font-semibold text-ink">Matched to this job:</dt>
                        <dd className="text-fern-hover">{tailorModal.targetKeywords.join(", ")}</dd>
                      </div>
                    )}
                    {tailorModal.removedSkills.length > 0 && (
                      <div className="flex flex-wrap gap-x-2 gap-y-1">
                        <dt className="font-semibold text-ink">Removed from Skills:</dt>
                        <dd className="text-muted">{tailorModal.removedSkills.join(", ")}</dd>
                      </div>
                    )}
                    {tailorModal.blockedTerms.length > 0 && (
                      <div className="flex flex-wrap gap-x-2 gap-y-1 text-marigold-ink bg-marigold-soft border-l-4 border-marigold rounded-control px-3 py-2">
                        <dt className="font-semibold">Not added (not in your resume):</dt>
                        <dd>{tailorModal.blockedTerms.join(", ")}</dd>
                      </div>
                    )}
                  </dl>
                )}
                <div className="flex flex-wrap items-center justify-end gap-2 text-xs">
                  <div className="inline-flex rounded-lg border border-gray-200 p-0.5 bg-gray-50">
                    <button
                      type="button"
                      onClick={async () => {
                        setTailorModal((m) => (m ? { ...m, activeTab: "pdf", loadingPdfPreview: true } : null));
                        try {
                          const blob = await api.jobs.downloadTailoredPdf(
                            tailorModal.jobId,
                            tailorModal.tailoredTex,
                            tailorModal.tailoredText
                          );
                          const url = URL.createObjectURL(blob);
                          setTailorModal((m) => {
                            if (!m) { URL.revokeObjectURL(url); return null; }
                            if (m.pdfPreviewUrl) URL.revokeObjectURL(m.pdfPreviewUrl);
                            return { ...m, pdfPreviewUrl: url, loadingPdfPreview: false };
                          });
                        } catch (err) {
                          setTailorModal((m) => (m ? { ...m, loadingPdfPreview: false, error: err instanceof Error ? err.message : "PDF preview failed." } : null));
                        }
                      }}
                      className={`px-2.5 py-1 rounded-md text-xs font-medium ${
                        tailorModal.activeTab === "pdf" ? "bg-white shadow-sm text-fern" : "text-gray-600"
                      }`}
                    >
                      PDF Preview
                    </button>
                    <button
                      type="button"
                      onClick={() => setTailorModal((m) => (m ? { ...m, activeTab: "text" } : null))}
                      className={`px-2.5 py-1 rounded-md text-xs font-medium ${
                        tailorModal.activeTab === "text" ? "bg-white shadow-sm text-fern" : "text-gray-600"
                      }`}
                    >
                      Plain Text
                    </button>
                    <button
                      type="button"
                      onClick={() => setTailorModal((m) => (m ? { ...m, activeTab: "tex" } : null))}
                      className={`px-2.5 py-1 rounded-md text-xs font-medium ${
                        tailorModal.activeTab === "tex" ? "bg-white shadow-sm text-fern" : "text-gray-600"
                      }`}
                    >
                      Overleaf .tex
                    </button>
                  </div>
                </div>

                {tailorModal.activeTab === "pdf" ? (
                  tailorModal.loadingPdfPreview ? (
                    <p className="text-xs text-gray-500 py-12 text-center border border-gray-200 rounded-lg bg-gray-50">
                      Rendering tailored PDF preview…
                    </p>
                  ) : tailorModal.pdfPreviewUrl ? (
                    <div className="border border-gray-200 rounded-lg overflow-hidden bg-gray-50">
                      <div className="flex items-center justify-between px-3 py-1.5 bg-white border-b border-gray-200 text-xs">
                        <span className="text-gray-600 font-medium">Tailored Resume PDF</span>
                        <a
                          href={tailorModal.pdfPreviewUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-fern hover:underline font-medium"
                        >
                          Open in New Tab
                        </a>
                      </div>
                      <iframe
                        src={tailorModal.pdfPreviewUrl}
                        title="Tailored Resume PDF Preview"
                        className="w-full h-[380px] bg-white"
                      />
                    </div>
                  ) : (
                    <p className="text-xs text-gray-500 py-8 text-center border border-gray-200 rounded-lg">
                      PDF preview unavailable — switch to Plain Text or Overleaf .tex.
                    </p>
                  )
                ) : tailorModal.activeTab === "tex" ? (
                  <textarea
                    rows={12}
                    value={tailorModal.tailoredTex}
                    onChange={(e) => setTailorModal((m) => (m ? { ...m, tailoredTex: e.target.value } : null))}
                    className="w-full border border-gray-300 rounded-lg px-3 py-2 text-xs font-mono"
                  />
                ) : (
                  <textarea
                    rows={12}
                    value={tailorModal.tailoredText}
                    onChange={(e) => setTailorModal((m) => (m ? { ...m, tailoredText: e.target.value } : null))}
                    className="w-full border border-gray-300 rounded-lg px-3 py-2 text-xs font-mono"
                  />
                )}

                {tailorModal.error && (
                  <p className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg p-2.5">
                    {tailorModal.error}
                  </p>
                )}
                {tailorModal.savedMsg && (
                  <p className="text-xs text-green-700 bg-green-50 border border-green-200 rounded-lg p-2.5">
                    {tailorModal.savedMsg}
                  </p>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={downloadTailoredPdf}
                      disabled={tailorModal.downloadingPdf || (!tailorModal.tailoredTex.trim() && !tailorModal.tailoredText.trim())}
                      className="px-3 py-1.5 rounded-lg bg-fern text-white text-xs font-semibold hover:bg-fern disabled:opacity-50"
                    >
                      {tailorModal.downloadingPdf ? "Generating PDF…" : "Download PDF"}
                    </button>
                    <button
                      type="button"
                      onClick={downloadTailoredTex}
                      disabled={!tailorModal.tailoredTex.trim()}
                      className="px-3 py-1.5 rounded-lg border border-gray-300 text-xs font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
                    >
                      Download .tex
                    </button>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setTailorModal(null)}
                      className="px-3 py-1.5 rounded-lg border border-gray-300 text-xs font-medium text-gray-700 hover:bg-gray-50"
                    >
                      Close
                    </button>
                    <button
                      type="button"
                      onClick={saveTailoredResume}
                      disabled={tailorModal.saving || !tailorModal.tailoredText.trim()}
                      className="px-3 py-1.5 rounded-lg border border-fern text-fern text-xs font-semibold hover:bg-indigo-50 disabled:opacity-50"
                    >
                      {tailorModal.saving ? "Saving…" : "Save to My Resumes"}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        const id = tailorModal.jobId;
                        setTailorModal(null);
                        autoApplyOne(id);
                      }}
                      className="px-4 py-1.5 rounded-lg bg-fern text-white text-xs font-semibold hover:bg-fern-hover"
                    >
                      Auto-Apply Now
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ─── Post Sources panel ───────────────────────────────────────────────────────

