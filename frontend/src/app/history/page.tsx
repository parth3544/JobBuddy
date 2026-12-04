"use client";
/**
 * Applied — every application, newest first.
 * Phones get a stacked list (a 6-column table does not fit 390px);
 * desktop keeps the scannable table. Both open the same answer details.
 */
import React, { useState, useEffect } from "react";
import { api, Application } from "@/lib/api";
import { ConfidenceBadge } from "@/components/ConfidenceBadge";
import { StatusBadge } from "@/components/StatusBadge";
import { AlertMessage } from "@/components/ui";
import { formatDate, SOURCE_LABELS } from "@/lib/utils";

function platformLabel(p: string) {
  return SOURCE_LABELS[p] ?? p.replace(/_/g, " ");
}

const PAGE_SIZE = 50;

/**
 * The list is slim (no ai_answers). The answers load the first time a row is
 * opened, and stay cached for this page view.
 */
function AnswerDetails({ app, full }: { app: Application; full: Application | null | undefined }) {
  if (full === undefined) {
    return <div className="bg-canvas px-4 py-4 text-sm text-muted">Loading answers…</div>;
  }
  const answers = Object.entries(full?.ai_answers ?? {});
  return (
    <div className="bg-canvas px-4 py-4">
      {app.status === "review" && (
        <p className="text-sm text-marigold-ink bg-marigold-soft border-l-4 border-marigold rounded-control px-3 py-2 mb-3">
          JobBuddy clicked Submit but saw no confirmation. Check the employer portal before you apply again.
        </p>
      )}
      <p className="text-sm font-semibold text-ink mb-2">
        {answers.length > 0 ? `Answers sent (${answers.length})` : "No answers were recorded for this application."}
      </p>
      {answers.length > 0 && (
        <dl className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {answers.map(([label, ans]) => (
            <div key={label} className="bg-surface border border-line rounded-control p-3">
              <div className="flex items-start justify-between gap-2 mb-1">
                <dt className="text-sm font-medium text-ink-2">{label}</dt>
                <ConfidenceBadge score={ans.confidence} />
              </div>
              <dd className="text-sm text-ink break-words">
                {Array.isArray(ans.value) ? ans.value.join(", ") : ans.value}
              </dd>
            </div>
          ))}
        </dl>
      )}
      <a
        href={app.job_url}
        target="_blank"
        rel="noopener noreferrer"
        className="mt-3 inline-block text-sm font-semibold text-fern hover:text-fern-hover underline underline-offset-4"
      >
        Open the job posting
      </a>
    </div>
  );
}

export default function HistoryPage() {
  const [apps, setApps] = useState<Application[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState<string | null>(null);
  const [details, setDetails] = useState<Record<string, Application | null>>({});
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    api.history.list(PAGE_SIZE, 0, true)
      .then((rows) => { setApps(rows); setHasMore(rows.length === PAGE_SIZE); })
      .catch((err: Error) => setError(err.message || "Could not load your applications. Refresh the page to try again."))
      .finally(() => setLoading(false));
  }, []);

  function loadMore() {
    setLoadingMore(true);
    api.history.list(PAGE_SIZE, apps.length, true)
      .then((rows) => { setApps((prev) => [...prev, ...rows]); setHasMore(rows.length === PAGE_SIZE); })
      .catch(() => {})
      .finally(() => setLoadingMore(false));
  }

  const toggle = (id: string) => {
    setExpanded((cur) => (cur === id ? null : id));
    if (!(id in details)) {
      api.history.get(id)
        .then((full) => setDetails((d) => ({ ...d, [id]: full })))
        .catch(() => setDetails((d) => ({ ...d, [id]: null })));
    }
  };

  return (
    <div>
      <h1 className="font-display text-3xl sm:text-4xl font-bold text-ink">Applied</h1>
      <p className="text-sm text-muted mt-1 mb-6 max-w-[60ch]">
        Every application JobBuddy sent or you submitted. Open one to see the answers that went out.
      </p>

      <AlertMessage msg={error ? { type: "err", text: error } : null} className="mb-4" />

      {loading && <p className="text-sm text-muted py-4">Loading…</p>}
      {!loading && !error && apps.length === 0 && (
        <div className="panel p-6">
          <p className="text-sm text-ink-2">
            No applications yet. Go to Find jobs and click Auto-apply on a match, or turn on smart autopilot in Settings.
          </p>
        </div>
      )}

      {apps.length > 0 && (
        <>
          {/* Phones */}
          <ul className="md:hidden panel divide-y divide-line overflow-hidden">
            {apps.map((app) => {
              const open = expanded === app.id;
              return (
                <li key={app.id}>
                  <button
                    type="button"
                    onClick={() => toggle(app.id)}
                    aria-expanded={open}
                    className="w-full text-left px-4 py-3.5 flex items-start gap-3 hover:bg-canvas"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="text-[15px] font-semibold text-ink leading-snug">{app.job_title ?? "Untitled role"}</p>
                      <p className="text-sm text-muted truncate">
                        {app.company_name ?? "Unknown company"}
                        {`, ${formatDate(app.created_at, true)}`}
                      </p>
                    </div>
                    <StatusBadge status={app.status} />
                  </button>
                  {open && <AnswerDetails app={app} full={details[app.id]} />}
                </li>
              );
            })}
          </ul>

          {/* Desktop */}
          <div className="hidden md:block panel overflow-hidden">
            <table className="w-full text-sm">
              <thead className="border-b border-line text-left text-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Role</th>
                  <th className="px-4 py-3 font-medium">Company</th>
                  <th className="px-4 py-3 font-medium">Source</th>
                  <th className="px-4 py-3 font-medium">Date</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Answer confidence</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {apps.map((app) => {
                  const open = expanded === app.id;
                  return (
                    <React.Fragment key={app.id}>
                      <tr
                        className={`cursor-pointer hover:bg-canvas ${open ? "bg-canvas" : ""}`}
                        onClick={() => toggle(app.id)}
                        aria-expanded={open}
                      >
                        <td className="px-4 py-3 font-semibold text-ink">{app.job_title ?? "Untitled role"}</td>
                        <td className="px-4 py-3 text-ink-2">{app.company_name ?? "Unknown"}</td>
                        <td className="px-4 py-3 text-ink-2 capitalize">{platformLabel(app.platform)}</td>
                        <td className="px-4 py-3 text-muted whitespace-nowrap">{formatDate(app.created_at, true)}</td>
                        <td className="px-4 py-3"><StatusBadge status={app.status} /></td>
                        <td className="px-4 py-3"><ConfidenceBadge score={app.avg_confidence} /></td>
                      </tr>
                      {open && (
                        <tr>
                          <td colSpan={6} className="p-0">
                            <AnswerDetails app={app} full={details[app.id]} />
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>

          {hasMore && (
            <div className="flex justify-center pt-4">
              <button
                type="button"
                onClick={loadMore}
                disabled={loadingMore}
                className="h-10 px-4 rounded-control border border-line-2 bg-surface text-sm font-semibold text-ink hover:bg-surface-2 disabled:opacity-50"
              >
                {loadingMore ? "Loading…" : "Load more applications"}
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
