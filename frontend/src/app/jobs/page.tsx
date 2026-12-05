"use client";
import { Suspense, lazy, useState, useEffect } from "react";
import Link from "next/link";
import { api } from "@/lib/api";

const AvailableJobsPanel = lazy(() =>
  import("@/components/jobs/AvailableJobsPanel").then((m) => ({ default: m.AvailableJobsPanel }))
);
const NeedsAnswerPanel = lazy(() =>
  import("@/components/jobs/NeedsAnswerPanel").then((m) => ({ default: m.NeedsAnswerPanel }))
);

function JobsTabSkeleton() {
  return (
    <div className="divide-y divide-gray-100" aria-busy="true" aria-label="Loading panel">
      {Array.from({ length: 4 }).map((_, i) => (
        <div key={i} className="py-4 px-1 animate-pulse space-y-2.5">
          <div className="h-4 bg-gray-200 rounded w-2/5" />
          <div className="h-3 bg-gray-100 rounded w-1/3" />
          <div className="h-3 bg-gray-100 rounded w-4/5" />
        </div>
      ))}
    </div>
  );
}

const TABS = [
  { id: "jobs" as const, label: "Found jobs" },
  { id: "needs-answer" as const, label: "Needs you" },
];
type TabId = typeof TABS[number]["id"];

export default function JobsPage() {
  const [tab, setTab] = useState<TabId>("jobs");
  const [pausedCount, setPausedCount] = useState(0);

  // Deep link from Home: /jobs?tab=needs-answer. Read once on mount (reading
  // window here avoids a Suspense boundary for useSearchParams).
  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get("tab");
    if (requested === "needs-answer") setTab("needs-answer");
  }, []);

  useEffect(() => {
    const delay = tab === "jobs" ? 350 : 0;
    const t = setTimeout(() => {
      api.jobs.getBlockedFields()
        .then((res) => setPausedCount(res.paused_job_count ?? 0))
        .catch(() => {});
    }, delay);
    return () => clearTimeout(t);
  }, [tab]);

  function selectTab(id: TabId) {
    setTab(id);
    const url = id === "jobs" ? "/jobs" : `/jobs?tab=${id}`;
    window.history.replaceState(null, "", url);
  }

  return (
    <div>
      <div className="flex items-start justify-between gap-4 mb-6">
        <div className="min-w-0">
          <h1 className="font-display text-3xl sm:text-4xl font-bold text-ink">Jobs</h1>
          <p className="text-sm text-muted mt-1 max-w-[60ch]">
            JobBuddy applies to safe matches for you. Jobs marked &ldquo;Needs you&rdquo; wait for your answer or your login.
          </p>
        </div>
        <Link
          href="/settings"
          className="shrink-0 inline-flex items-center h-10 px-3.5 rounded-control border border-line-2 bg-surface text-sm font-semibold text-ink hover:bg-surface-2 transition-colors"
        >
          <span className="sm:hidden">Settings</span>
          <span className="hidden sm:inline">Search settings</span>
        </Link>
      </div>

      <div role="tablist" aria-label="Job lists" className="grid grid-cols-2 sm:inline-grid sm:grid-cols-2 gap-1 p-1 mb-5 rounded-panel bg-surface-2 border border-line">
        {TABS.map(({ id, label }) => {
          const active = tab === id;
          return (
            <button
              key={id}
              role="tab"
              aria-selected={active}
              onClick={() => selectTab(id)}
              className={`inline-flex items-center justify-center gap-2 h-10 px-4 rounded-control text-sm font-semibold whitespace-nowrap transition-colors ${
                active ? "bg-surface text-ink border border-line" : "text-muted hover:text-ink border border-transparent"
              }`}
            >
              {label}
              {id === "needs-answer" && pausedCount > 0 && (
                <span className="inline-flex min-w-[20px] h-5 items-center justify-center rounded-full px-1.5 bg-marigold text-ink text-[11px] font-bold">
                  {pausedCount}
                </span>
              )}
            </button>
          );
        })}
      </div>

      <div className="panel p-3 sm:p-6">
        <Suspense fallback={<JobsTabSkeleton />}>
          {tab === "jobs" && <AvailableJobsPanel />}
          {tab === "needs-answer" && <NeedsAnswerPanel />}
        </Suspense>
      </div>
    </div>
  );
}
