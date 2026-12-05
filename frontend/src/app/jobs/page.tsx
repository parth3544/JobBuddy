import Link from "next/link";
import { JobsWorkspace } from "@/components/jobs/JobsWorkspace";

export default function JobsPage() {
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

      <JobsWorkspace />
    </div>
  );
}
