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

export function QueuePanel() {
  const [jobs, setJobs]           = useState<QueuedJobItem[]>([]);
  const [stats, setStats]         = useState<QueueStats | null>(null);
  const [loading, setLoading]     = useState(true);
  const [triggering, setTriggering] = useState(false);
  const [scanning, setScanning]   = useState(false);
  const [triggerMsg, setTriggerMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [searchQuery, setSearchQuery]   = useState("");
  const [selected, setSelected]   = useState<Set<string>>(new Set());
  const [bulkWorking, setBulkWorking] = useState(false);
  const [clearConfirm, setClearConfirm] = useState(false);

  const loadQueue = useCallback(() => {
    setLoading(true);
    Promise.all([api.jobs.getQueue(statusFilter || undefined), api.jobs.getStats()])
      .then(([q, s]) => { setJobs(q); setStats(s); setSelected(new Set()); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [statusFilter]);

  useEffect(() => { loadQueue(); }, [loadQueue]);

  const hasApplying = jobs.some((j) => j.status === "applying");
  useEffect(() => {
    if (!hasApplying) return;
    const t = setInterval(loadQueue, 3000);
    return () => clearInterval(t);
  }, [hasApplying, loadQueue]);

  function toggleSelect(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }

  function toggleSelectAll() {
    if (selected.size === visibleJobs.length) setSelected(new Set());
    else setSelected(new Set(visibleJobs.map((j) => j.id)));
  }

  const q = searchQuery.toLowerCase();
  const visibleJobs = jobs.filter((job) =>
    !q || (job.job_title ?? "").toLowerCase().includes(q) ||
    (job.company_name ?? "").toLowerCase().includes(q) ||
    (job.location ?? "").toLowerCase().includes(q)
  );

  const allSelected  = visibleJobs.length > 0 && selected.size === visibleJobs.length;
  const someSelected = selected.size > 0 && !allSelected;
  const selectedJobs = visibleJobs.filter((j) => selected.has(j.id));

  const canBulkRetry    = selectedJobs.some((j) => j.status === "paused" || j.status === "failed");
  const canBulkForceFail = selectedJobs.some((j) => j.status === "applying");
  const canBulkDelete   = selectedJobs.length > 0;

  async function bulkRetry() {
    setBulkWorking(true);
    await Promise.allSettled(
      selectedJobs.filter((j) => j.status === "paused" || j.status === "failed").map((j) => api.jobs.retryJob(j.id))
    );
    setBulkWorking(false);
    loadQueue();
  }

  async function bulkForceFail() {
    setBulkWorking(true);
    await Promise.allSettled(
      selectedJobs.filter((j) => j.status === "applying").map((j) => api.jobs.markFailed(j.id, "Manually marked as failed"))
    );
    setBulkWorking(false);
    loadQueue();
  }

  async function bulkDelete() {
    setBulkWorking(true);
    try {
      await api.jobs.bulkDeleteJobs(selectedJobs.map((j) => j.id));
      setSelected(new Set());
    } catch { /* ignore */ }
    setBulkWorking(false);
    loadQueue();
  }

  async function handleDeleteJob(jobId: string) {
    try { await api.jobs.deleteJob(jobId); loadQueue(); } catch { /* ignore */ }
  }

  async function handleTrigger() {
    setTriggering(true); setTriggerMsg(null);
    try {
      const r = await api.jobs.trigger();
      setTriggerMsg({ type: "ok", text: r.message });
      setTimeout(loadQueue, 5000);
    } catch (err) {
      setTriggerMsg({ type: "err", text: err instanceof Error ? err.message : "Trigger failed." });
    } finally {
      setTriggering(false);
    }
  }

  async function handleScanCareers() {
    setScanning(true); setTriggerMsg(null);
    try {
      const r = await api.jobs.scanCareers();
      setTriggerMsg({ type: "ok", text: `Scanning ${r.urls.length} career page(s)... check back in a moment.` });
      setTimeout(loadQueue, 8000);
    } catch (err) {
      setTriggerMsg({ type: "err", text: err instanceof Error ? err.message : "Scan failed." });
    } finally {
      setScanning(false);
    }
  }

  async function handleRetry(jobId: string) {
    try { await api.jobs.retryJob(jobId); loadQueue(); } catch { /* ignore */ }
  }

  async function handleForceFail(jobId: string) {
    try { await api.jobs.markFailed(jobId, "Manually marked as failed"); loadQueue(); } catch { /* ignore */ }
  }

  async function handleClear(status: string) {
    try { await api.jobs.clearQueue(status); loadQueue(); } catch { /* ignore */ }
  }

  async function handleClearAll() {
    try { await api.jobs.clearAllQueue(); loadQueue(); } catch { /* ignore */ }
    setClearConfirm(false);
  }

  return (
    <div>
      {/* Stats row */}
      {stats && (
        <div className="flex flex-wrap gap-2 mb-4">
          {(["queued", "applying", "done", "failed", "skipped"] as const).map((s) => (
            <button
              key={s}
              onClick={() => setStatusFilter(statusFilter === s ? "" : s)}
              className={`rounded-lg border p-2.5 text-center transition-colors min-w-[80px] ${statusFilter === s ? "border-blue-500 bg-blue-50" : "border-gray-200 bg-white hover:bg-gray-50"}`}
            >
              <p className="text-xl font-bold text-gray-900">{stats[s]}</p>
              <p className="text-xs text-gray-500 capitalize mt-0.5">{s}</p>
            </button>
          ))}
          {(stats.pending_enrichment ?? 0) > 0 && (
            <div className="rounded-lg border border-yellow-300 bg-yellow-50 p-2.5 text-center min-w-[80px]">
              <p className="text-xl font-bold text-yellow-700">{stats.pending_enrichment}</p>
              <p className="text-xs text-yellow-600 mt-0.5">Enriching…</p>
            </div>
          )}
        </div>
      )}

      {/* Top actions */}
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <Button onClick={handleTrigger} loading={triggering} loadingText="Searching...">
          Search All Platforms Now
        </Button>
        <Button onClick={handleScanCareers} loading={scanning} loadingText="Scanning...">
          Scan Career Pages
        </Button>
        <Button variant="secondary" onClick={loadQueue}>Refresh</Button>
        <div className="ml-auto flex gap-2 items-center">
          <button onClick={() => handleClear("done")} className="text-xs text-gray-400 hover:text-red-600">Clear done</button>
          <button onClick={() => handleClear("failed")} className="text-xs text-gray-400 hover:text-red-600">Clear failed</button>
          <button onClick={() => handleClear("paused")} className="text-xs text-gray-400 hover:text-red-600">Clear paused</button>
          {clearConfirm ? (
            <span className="flex items-center gap-1.5 text-xs">
              <span className="text-red-700">Delete ALL?</span>
              <button onClick={handleClearAll} className="text-red-600 hover:underline font-medium">Yes</button>
              <button onClick={() => setClearConfirm(false)} className="text-gray-400 hover:underline">No</button>
            </span>
          ) : (
            <button onClick={() => setClearConfirm(true)} className="text-xs text-red-500 hover:text-red-700 font-medium">Clear All</button>
          )}
        </div>
      </div>

      <AlertMessage msg={triggerMsg} className="mb-3" />

      {statusFilter && (
        <div className="flex items-center gap-2 mb-3 text-sm text-gray-600">
          Showing: <StatusBadge status={statusFilter} />
          <button onClick={() => setStatusFilter("")} className="text-xs text-blue-600 hover:underline">Clear filter</button>
        </div>
      )}

      {/* Bulk action bar */}
      {selected.size > 0 && (
        <div className="flex items-center gap-3 bg-blue-50 border border-blue-200 rounded-lg px-4 py-2.5 mb-3">
          <span className="text-sm font-medium text-blue-900">{selected.size} selected</span>
          <div className="h-4 w-px bg-blue-200" />
          {canBulkRetry && (
            <button onClick={bulkRetry} disabled={bulkWorking}
              className="px-3 py-1 bg-blue-600 text-white text-xs rounded-lg hover:bg-blue-700 disabled:opacity-50">
              {bulkWorking ? "…" : "Retry"}
            </button>
          )}
          {canBulkForceFail && (
            <button onClick={bulkForceFail} disabled={bulkWorking}
              className="px-3 py-1 bg-red-500 text-white text-xs rounded-lg hover:bg-red-600 disabled:opacity-50">
              {bulkWorking ? "…" : "Force Fail"}
            </button>
          )}
          {canBulkDelete && (
            <button onClick={bulkDelete} disabled={bulkWorking}
              className="px-3 py-1 bg-gray-700 text-white text-xs rounded-lg hover:bg-gray-800 disabled:opacity-50">
              {bulkWorking ? "…" : "Delete"}
            </button>
          )}
          <button onClick={() => setSelected(new Set())} className="ml-auto text-xs text-blue-600 hover:underline">
            Deselect all
          </button>
        </div>
      )}

      {/* Search bar */}
      <div className="flex items-center gap-2 mb-3">
        <input
          type="text"
          placeholder="Search title, company, location…"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          className="flex-1 min-w-0 border border-gray-300 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
        />
        {searchQuery && <button onClick={() => setSearchQuery("")} className="text-xs text-blue-600 hover:underline">Clear</button>}
        <span className="text-xs text-gray-400">{visibleJobs.length} of {jobs.length} jobs</span>
      </div>

      {/* Mobile queue cards */}
      <div className="md:hidden space-y-2.5">
        {visibleJobs.map((job) => (
          <div
            key={job.id}
            onClick={() => setExpandedId(expandedId === job.id ? null : job.id)}
            className="bg-white rounded-panel border border-gray-200 p-3.5 space-y-2 cursor-pointer"
          >
            <div className="flex items-start gap-2.5">
              <input
                type="checkbox"
                checked={selected.has(job.id)}
                onClick={(e) => e.stopPropagation()}
                onChange={() => toggleSelect(job.id)}
                className="mt-1 rounded border-gray-300 text-blue-600 focus:ring-blue-500"
              />
              <div className="min-w-0 flex-1">
                <a
                  href={job.job_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  className="font-semibold text-sm text-gray-900 hover:underline break-words block"
                >
                  {job.job_title ?? "Unknown Title"}
                </a>
                <p className="text-xs text-gray-500 truncate">
                  {job.company_name ?? "—"} · {job.source ?? "—"}
                </p>
              </div>
              <StatusBadge status={job.status} />
            </div>

            {job.status === "applying" && job.error_message && (
              <p className="text-xs text-indigo-700 bg-indigo-50 border border-indigo-200 rounded px-2.5 py-1.5 font-medium break-words">
                Live step: {job.error_message}
              </p>
            )}

            <div className="flex items-center justify-between gap-2 pt-1 text-xs">
              <span className="text-gray-400">{formatDate(job.queued_at, true)}</span>
              <div className="flex items-center gap-3" onClick={(e) => e.stopPropagation()}>
                {(job.status === "paused" || job.status === "failed") && (
                  <button onClick={() => handleRetry(job.id)} className="text-blue-600 font-medium hover:underline">
                    Retry
                  </button>
                )}
                {job.status === "done" && (
                  <Link href="/history" className="text-indigo-600 font-medium hover:underline">
                    View filled
                  </Link>
                )}
                {job.status === "applying" && (
                  <button onClick={() => handleForceFail(job.id)} className="text-red-500 font-medium hover:underline">
                    Force Fail
                  </button>
                )}
                <button onClick={() => handleDeleteJob(job.id)} className="text-gray-400 hover:text-red-600" title="Delete">
                  ✕
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Desktop job table */}
      <div className="hidden md:block bg-white rounded-panel border border-gray-200 overflow-x-auto">
        <table className="w-full text-sm min-w-[640px]">
          <thead className="bg-gray-50 border-b border-gray-200">
            <tr>
              <th className="px-3 py-3 w-8">
                <input
                  type="checkbox"
                  checked={allSelected}
                  ref={(el) => { if (el) el.indeterminate = someSelected; }}
                  onChange={toggleSelectAll}
                  className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                />
              </th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Job</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Company</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Salary</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Source</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Queued</th>
              <th className="px-4 py-3 text-left font-medium text-gray-600">Status</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {loading && <tr><td className="px-4 py-4 text-gray-400" colSpan={8}>Loading…</td></tr>}
            {!loading && visibleJobs.length === 0 && (
              <tr>
                <td className="px-4 py-6 text-gray-400" colSpan={8}>
                  {jobs.length > 0
                    ? "No jobs match your search/filter."
                    : <>No jobs {statusFilter ? `with status "${statusFilter}"` : "queued yet"}. Click <strong>Search All Platforms Now</strong> or <strong>Scan Career Pages</strong>.</>
                  }
                </td>
              </tr>
            )}
            {visibleJobs.map((job) => (
              <React.Fragment key={job.id}>
                <tr
                  className={`hover:bg-gray-50 cursor-pointer ${selected.has(job.id) ? "bg-blue-50" : ""}`}
                  onClick={() => setExpandedId(expandedId === job.id ? null : job.id)}
                >
                  <td className="px-3 py-3" onClick={(e) => e.stopPropagation()}>
                    <input
                      type="checkbox"
                      checked={selected.has(job.id)}
                      onChange={() => toggleSelect(job.id)}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                  </td>
                  <td className="px-4 py-3 font-medium text-gray-900 max-w-[220px]">
                    <a href={job.job_url} target="_blank" rel="noopener noreferrer"
                      className="hover:text-blue-600 hover:underline truncate block"
                      onClick={(e) => e.stopPropagation()}>
                      {job.job_title ?? "Unknown Title"}
                    </a>
                    <div className="flex items-center gap-1.5 mt-0.5 flex-wrap">
                      <span className={`inline-flex px-1.5 py-0 rounded text-xs font-medium ${LEVEL_COLORS[job.job_level ?? detectLevel(job.job_title, job.experience_years)]}`}>
                        {LEVEL_LABELS[job.job_level ?? detectLevel(job.job_title, job.experience_years)]}
                      </span>
                      {job.experience_years && (
                        <span className="text-xs text-blue-600 bg-blue-50 px-1.5 rounded">{job.experience_years}</span>
                      )}
                      {job.job_type && (
                        <span className="text-xs text-purple-600 bg-purple-50 px-1.5 rounded capitalize">{job.job_type}</span>
                      )}
                      {!job.easy_apply && <span className="text-xs text-orange-600 font-normal">External form</span>}
                    </div>
                    {job.status === "applying" && job.error_message && (
                      <p className="text-[11px] text-indigo-600 mt-1 truncate" title={job.error_message}>
                        {job.error_message}
                      </p>
                    )}
                  </td>
                  <td className="px-4 py-3 text-gray-600 max-w-[140px] truncate">{job.company_name ?? "—"}</td>
                  <td className="px-4 py-3 text-gray-500 text-xs">{job.salary_text ?? "—"}</td>
                  <td className="px-4 py-3 text-gray-400 text-xs">{SOURCE_LABELS[job.source ?? ""] ?? job.source ?? "—"}</td>
                  <td className="px-4 py-3 text-gray-400 text-xs">{formatDate(job.queued_at)}</td>
                  <td className="px-4 py-3"><StatusBadge status={job.status} /></td>
                  <td className="px-4 py-3 text-right">
                    <div className="flex items-center justify-end gap-2">
                      {(job.status === "paused" || job.status === "failed") && (
                        <button onClick={(e) => { e.stopPropagation(); handleRetry(job.id); }}
                          className="text-xs text-blue-600 hover:underline">Retry</button>
                      )}
                      {job.status === "done" && (
                        <Link href="/history" onClick={(e) => e.stopPropagation()}
                          className="text-xs text-indigo-600 hover:underline whitespace-nowrap">View filled</Link>
                      )}
                      {job.status === "applying" && (
                        <button onClick={(e) => { e.stopPropagation(); handleForceFail(job.id); }}
                          className="text-xs text-red-500 hover:underline">Force Fail</button>
                      )}
                      <button onClick={(e) => { e.stopPropagation(); handleDeleteJob(job.id); }}
                        className="text-xs text-gray-400 hover:text-red-600" title="Delete">✕</button>
                    </div>
                  </td>
                </tr>
                {expandedId === job.id && (
                  <tr>
                    <td colSpan={8} className="px-4 pb-4 pt-0 bg-gray-50 border-b border-gray-200">
                      {(job.skills && job.skills.length > 0) && (
                        <div className="flex flex-wrap gap-1 mt-2 mb-1">
                          {job.skills.map((s) => (
                            <span key={s} className="text-xs bg-white text-gray-600 px-1.5 py-0 rounded border border-gray-200">{s}</span>
                          ))}
                        </div>
                      )}
                      {(job.description ?? job.description_snippet) && (
                        <p className="text-xs text-gray-600 mb-2 mt-2 whitespace-pre-line line-clamp-6">
                          {job.description ?? job.description_snippet}
                        </p>
                      )}
                      {job.blocked_fields && job.blocked_fields.length > 0 && (
                        <div className="text-xs text-orange-700 bg-orange-50 rounded p-2 mt-2">
                          <strong>Blocked fields (answer these in the &ldquo;Needs Answer&rdquo; tab):</strong>
                          <ul className="list-disc list-inside mt-1 space-y-0.5">
                            {job.blocked_fields.map((f, idx) => {
                              const label = typeof f === "string" ? f : (f as { question?: string }).question ?? "";
                              return <li key={`${label}-${idx}`}>{label}</li>;
                            })}
                          </ul>
                        </div>
                      )}
                      {job.error_message && (
                        job.status === "applying" ? (
                          <p className="text-xs text-indigo-700 bg-indigo-50 border border-indigo-200 rounded px-2.5 py-1.5 mt-2 font-medium">
                            Live step: {job.error_message}
                          </p>
                        ) : (
                          <p className="text-xs text-red-600 mt-2">Error: {job.error_message}</p>
                        )
                      )}
                      {!job.description_snippet && !job.blocked_fields && !job.error_message && (
                        <p className="text-xs text-gray-400 mt-2 italic">No additional details.</p>
                      )}
                    </td>
                  </tr>
                )}
              </React.Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ─── Match button ─────────────────────────────────────────────────────────────

