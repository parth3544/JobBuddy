"use client";
import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { api, JobSearchConfig, QueuedJobItem, QueueStats, BlockedFieldsResponse } from "@/lib/api";
import { Toggle } from "@/components/Toggle";
import { StatusBadge, STATUS_COLORS } from "@/components/StatusBadge";
import { ViewedFilter } from "@/components/ViewedFilter";
import { TagInput, UrlListInput, Button, AlertMessage } from "@/components/ui";
import { formatDate, toUtcMs, detectLevel, LEVEL_LABELS, LEVEL_COLORS, SOURCE_LABELS, VERDICT_STYLE, VERDICT_LABEL } from "@/lib/utils";
import { filterAvailableJobs, sortAvailableJobs, primaryCity, wordMatchScore, toggleInList, SortMode, ViewedFilterMode } from "@/lib/jobFilters";
import { useViewedJobs } from "@/hooks/useViewedJobs";
import { MatchButton } from "@/components/jobs/MatchButton";

const POST_SOURCE_TYPES = new Set(["linkedin_post", "linkedin_profile", "google_form", "youtube"]);

const POST_SOURCE_ABBREVIATIONS: Record<string, string> = {
  linkedin_post: "LI",
  linkedin_profile: "LI",
  google_form: "GF",
  youtube: "YT",
};

export function PostSourcesPanel() {
  const [jobs, setJobs]           = useState<QueuedJobItem[]>([]);
  const [loading, setLoading]     = useState(true);
  const [scanning, setScanning]   = useState(false);
  const [msg, setMsg]             = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [warning, setWarning]     = useState("");
  const [sourceFilter, setSourceFilter] = useState("");
  const [searchQuery, setSearchQuery]   = useState("");
  const [sortBy, setSortBy]       = useState<"newest" | "oldest" | "score" | "salary">("newest");
  const [viewedFilter, setViewedFilter] = useState<"all" | "new" | "seen">("all");
  const [selected, setSelected]   = useState<Set<string>>(new Set());
  const [working, setWorking]     = useState(false);
  const { viewedIds, markViewed } = useViewedJobs();

  function load() {
    setLoading(true);
    api.jobs.getQueue(undefined, 500)
      .then((all) => setJobs(all.filter((j) => POST_SOURCE_TYPES.has(j.source ?? ""))))
      .catch(() => {})
      .finally(() => setLoading(false));
  }

  useEffect(() => { load(); }, []);

  async function handleScanPosts() {
    setScanning(true); setMsg(null); setWarning("");
    try {
      const r = await api.jobs.scanPosts();
      setMsg({ type: "ok", text: r.message });
      if (r.warning) setWarning(r.warning);
      setTimeout(load, 15000);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Scan failed." });
    } finally {
      setScanning(false);
    }
  }

  async function deleteSelected() {
    setWorking(true);
    try {
      await api.jobs.bulkDeleteJobs(Array.from(selected));
      setJobs((prev) => prev.filter((j) => !selected.has(j.id)));
      setSelected(new Set());
    } catch { /* ignore */ }
    setWorking(false);
  }

  const q = searchQuery.toLowerCase();
  const filtered = jobs.filter((j) => {
    if (sourceFilter && j.source !== sourceFilter) return false;
    if (viewedFilter === "new" && viewedIds.has(j.id)) return false;
    if (viewedFilter === "seen" && !viewedIds.has(j.id)) return false;
    if (!q) return true;
    return (
      (j.job_title ?? "").toLowerCase().includes(q) ||
      (j.company_name ?? "").toLowerCase().includes(q)
    );
  });

  // Extract a numeric salary value for sorting — returns -1 if unknown (goes to bottom)
  function parseSalaryNum(sal: string | null): number {
    if (!sal || /not\s+disclosed|n\.?a\.?|confidential/i.test(sal)) return -1;
    // Match first number in the string (handles ₹5–10 LPA, $100k–$150k, etc.)
    const m = sal.replace(/,/g, "").match(/[\d.]+/);
    if (!m) return -1;
    let n = parseFloat(m[0]);
    // Normalise LPA to thousands so they sort alongside $ amounts
    if (/lpa/i.test(sal)) n = n * 1000;
    if (/k\b/i.test(sal)) n = n * 1;  // already in k
    return n;
  }

  const visible = [...filtered].sort((a, b) => {
    if (sortBy === "score") return (b.match_score ?? 0) - (a.match_score ?? 0);
    if (sortBy === "oldest") {
      const aMs = toUtcMs(a.queued_at);
      const bMs = toUtcMs(b.queued_at);
      // No date → bottom
      if (!aMs && !bMs) return 0;
      if (!aMs) return 1;
      if (!bMs) return -1;
      return aMs - bMs;
    }
    if (sortBy === "salary") {
      const aS = parseSalaryNum(a.salary_text);
      const bS = parseSalaryNum(b.salary_text);
      // Unknown salary → bottom
      if (aS < 0 && bS < 0) return 0;
      if (aS < 0) return 1;
      if (bS < 0) return -1;
      return bS - aS;
    }
    // newest (default) — no date → bottom
    const aMs = toUtcMs(a.queued_at);
    const bMs = toUtcMs(b.queued_at);
    if (!aMs && !bMs) return 0;
    if (!aMs) return 1;
    if (!bMs) return -1;
    return bMs - aMs;
  });

  const newCount = jobs.filter((j) => !viewedIds.has(j.id)).length;

  return (
    <div>
      {/* Header */}
      <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
        <div>
          <h2 className="text-base font-semibold text-gray-900">Job Post Sources</h2>
          <p className="text-xs text-gray-500 mt-0.5">
            Jobs found in LinkedIn posts, Google Forms, specific profiles and YouTube channels.
            Uses Google X-Ray search (past 24h, 10 pages deep).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={load}
            className="text-xs border border-gray-200 rounded px-2 py-1 text-gray-500 hover:text-blue-600">↺ Refresh</button>
          <button onClick={handleScanPosts} disabled={scanning}
            className="px-4 py-2 bg-purple-600 text-white rounded-lg text-sm font-medium hover:bg-purple-700 disabled:opacity-50">
            {scanning ? "Scanning..." : "Scan Now"}
          </button>
        </div>
      </div>

      <AlertMessage msg={msg} className="mb-2" />
      {warning && (
        <div className="text-xs text-amber-800 bg-amber-50 border border-amber-300 rounded px-3 py-2 mb-3">
          <strong>No SerpAPI key:</strong> {warning}
          <br /><span className="text-amber-700 mt-1 block">
            Configure your SerpAPI key in <Link href="/settings" className="underline font-medium">Settings</Link> to enable LinkedIn post scanning.
          </span>
        </div>
      )}

      {/* Source legend */}
      <div className="flex items-center gap-3 mb-3 flex-wrap">
        {Object.entries(SOURCE_LABELS)
          .filter(([k]) => POST_SOURCE_TYPES.has(k))
          .map(([key, label]) => (
            <button key={key}
              onClick={() => setSourceFilter(sourceFilter === key ? "" : key)}
              className={`flex items-center gap-1 px-2 py-0.5 rounded-full text-xs border transition-colors ${sourceFilter === key ? "bg-purple-600 text-white border-purple-600" : "bg-white text-gray-600 border-gray-200 hover:border-purple-400"}`}>
              <span className="text-[10px] font-bold opacity-70">{POST_SOURCE_ABBREVIATIONS[key]}</span> {label}
              <span className="text-xs opacity-60">({jobs.filter((j) => j.source === key).length})</span>
            </button>
          ))}
        {sourceFilter && <button onClick={() => setSourceFilter("")} className="text-xs text-blue-600 hover:underline">Clear</button>}
        <span className="text-xs text-gray-400 ml-auto">{visible.length} of {jobs.length} posts
          {newCount > 0 && <span className="ml-1 text-purple-600 font-medium">· {newCount} new</span>}
        </span>
      </div>

      {/* Search + sort + viewed filter */}
      <div className="flex items-center gap-2 mb-3 flex-wrap">
        <input type="text" placeholder="Search title, company…" value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="flex-1 min-w-[160px] border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-purple-400" />

        <ViewedFilter value={viewedFilter} onChange={setViewedFilter} newCount={newCount} activeColor="purple" />

        <select value={sortBy} onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
          className="border border-gray-300 rounded-lg px-3 py-1.5 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-purple-400">
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="salary">Highest salary</option>
          <option value="score">AI Score</option>
        </select>

        {(searchQuery || viewedFilter !== "all") && (
          <button onClick={() => { setSearchQuery(""); setViewedFilter("all"); }}
            className="text-xs text-blue-600 hover:underline">Clear</button>
        )}
      </div>

      {/* Bulk bar */}
      {selected.size > 0 && (
        <div className="flex items-center gap-3 bg-red-50 border border-red-200 rounded-lg px-4 py-2.5 mb-3">
          <span className="text-sm font-medium text-red-900">{selected.size} selected</span>
          <button onClick={deleteSelected} disabled={working}
            className="px-3 py-1 bg-red-600 text-white text-xs rounded-lg hover:bg-red-700 disabled:opacity-50">
            {working ? "…" : "Delete selected"}
          </button>
          <button onClick={() => setSelected(new Set())} className="ml-auto text-xs text-red-600 hover:underline">Deselect</button>
        </div>
      )}

      {loading && <p className="text-gray-400 text-sm py-8 text-center">Loading…</p>}
      {!loading && visible.length === 0 && (
        <div className="text-center py-12">
          <p className="text-gray-400 text-sm mb-3">
            {jobs.length > 0 ? "No posts match your filter." : "No post-source jobs yet."}
          </p>
          {jobs.length === 0 && (
            <p className="text-xs text-gray-400">
              Click <strong>Scan Now</strong> to search LinkedIn posts, Google Forms and your configured profiles/channels.
            </p>
          )}
        </div>
      )}

      <div className="divide-y divide-gray-100">
        {visible.map((job) => {
          const isSelected  = selected.has(job.id);
          const isViewed    = viewedIds.has(job.id);
          const abbr        = POST_SOURCE_ABBREVIATIONS[job.source ?? ""] ?? "—";
          const sourceLabel = SOURCE_LABELS[job.source ?? ""] ?? job.source ?? "—";

          return (
            <div key={job.id}
              className={`flex items-start gap-3 py-3 px-1 rounded hover:bg-gray-50 ${isSelected ? "bg-red-50" : isViewed ? "opacity-70" : ""}`}>
              <input type="checkbox" checked={isSelected}
                onChange={() => setSelected((prev) => { const n = new Set(prev); n.has(job.id) ? n.delete(job.id) : n.add(job.id); return n; })}
                className="rounded border-gray-300 flex-shrink-0 mt-1" />

              <span className="text-xs font-bold text-gray-400 flex-shrink-0 mt-1 w-6 text-center" title={sourceLabel}>{abbr}</span>

              <div className="flex-1 min-w-0">
                <a href={job.job_url} target="_blank" rel="noopener noreferrer"
                  onClick={() => markViewed(job.id)}
                  className={`font-medium text-sm hover:text-purple-600 hover:underline truncate block ${isViewed ? "text-gray-400" : "text-gray-900"}`}>
                  {!isViewed && <span className="inline-block w-2 h-2 bg-blue-500 rounded-full mr-1.5 align-middle"></span>}
                  {job.job_title ?? "Job Opening"}
                </a>
                <div className="flex items-center gap-2 mt-0.5 flex-wrap">
                  {job.company_name && <span className="text-xs text-gray-500">{job.company_name}</span>}
                  <span className={`text-xs px-1.5 py-0 rounded border ${
                    job.source === "google_form"        ? "bg-blue-50 text-blue-700 border-blue-200" :
                    job.source === "youtube"            ? "bg-red-50 text-red-700 border-red-200" :
                    job.source === "linkedin_profile"   ? "bg-indigo-50 text-indigo-700 border-indigo-200" :
                    "bg-purple-50 text-purple-700 border-purple-200"
                  }`}>{sourceLabel}</span>
                  {job.salary_text && (
                    <span className="text-xs font-medium text-green-700 bg-green-50 px-1.5 rounded">{job.salary_text}</span>
                  )}
                </div>
                {job.description_snippet && (
                  <p className="text-xs text-gray-400 mt-1 line-clamp-2 leading-snug">{job.description_snippet}</p>
                )}
                {job.match_reason && (
                  <p className="text-xs text-gray-500 mt-0.5 italic">{job.match_reason}</p>
                )}
              </div>

              <div className="flex-shrink-0 flex flex-col items-end gap-1">
                {job.match_verdict ? (
                  <span className={`text-xs px-2 py-0.5 rounded border font-medium ${VERDICT_STYLE[job.match_verdict] ?? "bg-gray-100 text-gray-600 border-gray-200"}`}>
                    {VERDICT_LABEL[job.match_verdict] ?? job.match_verdict} {job.match_score}/5
                  </span>
                ) : (
                  <MatchButton jobId={job.id} onResult={(r) => {
                    setJobs((prev) => prev.map((j) =>
                      j.id === job.id ? { ...j, match_score: r.score, match_reason: r.reason, match_verdict: r.verdict } : j
                    ));
                  }} />
                )}
                <span className="text-xs text-gray-300">{formatDate(job.queued_at, true)}</span>
              </div>

              <button onClick={() => api.jobs.deleteJob(job.id).then(() => setJobs((p) => p.filter((j) => j.id !== job.id)))}
                className="flex-shrink-0 text-gray-300 hover:text-red-500 text-lg leading-none mt-0.5">✕</button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

