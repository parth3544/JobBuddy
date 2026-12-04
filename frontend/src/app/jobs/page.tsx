"use client";
import { useState, useEffect } from "react";
import Link from "next/link";
import { AvailableJobsPanel } from "@/components/jobs/AvailableJobsPanel";
import { NeedsAnswerPanel } from "@/components/jobs/NeedsAnswerPanel";
import { api } from "@/lib/api";

const TABS = [
  { id: "jobs"         as const, label: "Jobs" },
  { id: "needs-answer" as const, label: "Needs Answer" },
];

export default function JobsPage() {
  const [tab, setTab] = useState<typeof TABS[number]["id"]>("jobs");
  const [pausedCount, setPausedCount] = useState(0);

  useEffect(() => {
    api.jobs.getBlockedFields()
      .then((res) => setPausedCount(res.paused_job_count ?? 0))
      .catch(() => {});
  }, [tab]);

  return (
    <div>
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3 mb-6">
        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-bold text-[#1E1B2E] mb-1">
            Jobs
          </h1>
          <p className="text-sm text-[#57536E]">
            Scan for matching roles, auto-apply in the background, and answer any questions.
          </p>
        </div>
        <Link
          href="/settings"
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#FFFDF9] border border-[#D4CBB3] text-xs font-semibold text-[#1E1B2E] hover:bg-[#F2ECE1] transition-colors self-start sm:self-auto shrink-0"
        >
          Search &amp; Domain Settings
        </Link>
      </div>

      <div className="flex gap-1.5 mb-6 overflow-x-auto pb-1 border-b border-[#E5DEC9]">
        {TABS.map(({ id, label }) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium whitespace-nowrap border-b-2 -mb-px transition-colors ${
              tab === id
                ? "border-[#4F46E5] text-[#4F46E5]"
                : "border-transparent text-[#57536E] hover:text-[#1E1B2E]"
            }`}
          >
            <span>{label}</span>
            {id === "needs-answer" && pausedCount > 0 && (
              <span className="px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-800 text-[11px] font-bold">
                {pausedCount}
              </span>
            )}
          </button>
        ))}
      </div>

      <div className="bento-card rounded-2xl p-4 sm:p-6">
        {tab === "jobs"         && <AvailableJobsPanel />}
        {tab === "needs-answer" && <NeedsAnswerPanel />}
      </div>
    </div>
  );
}
