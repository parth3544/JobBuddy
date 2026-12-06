"use client";
/**
 * Home — the daily check-in.
 *
 * The page answers two questions, in this order:
 *   1. What did JobBuddy do for me?   (fern)
 *   2. What needs me?                 (marigold)
 * Everything else (recent applications, setup) sits below, quieter.
 */
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, Application, DashboardSummary } from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";

interface HomeData {
  apps: Application[];
  readyJobs: number;
  questions: number;
  pausedJobs: number;
  autopilotOn: boolean;
}

const DASHBOARD_CACHE_KEY = "jb_dashboard_cache_v1";

function readCachedDashboard(): HomeData | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(DASHBOARD_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { email?: string; data?: HomeData; savedAt?: number };
    const currentEmail = window.localStorage.getItem("user_email") || "";
    if ((parsed.email || "") !== currentEmail) return null;
    if (!parsed.data || typeof parsed.savedAt !== "number") return null;
    if (Date.now() - parsed.savedAt > 15 * 60_000) return null;
    return parsed.data;
  } catch {
    return null;
  }
}

function writeCachedDashboard(data: HomeData): void {
  if (typeof window === "undefined") return;
  try {
    const email = window.localStorage.getItem("user_email") || "";
    window.localStorage.setItem(
      DASHBOARD_CACHE_KEY,
      JSON.stringify({ email, data, savedAt: Date.now() })
    );
  } catch { /* ignore quota errors */ }
}

function fromSummary(summary: DashboardSummary): HomeData {
  return {
    apps: Array.isArray(summary.applications) ? summary.applications : [],
    readyJobs: summary.stats?.queued ?? 0,
    questions: summary.blocked_questions_count ?? 0,
    pausedJobs: summary.paused_job_count ?? 0,
    autopilotOn: !!summary.auto_pilot_enabled,
  };
}

function isToday(iso: string | undefined) {
  if (!iso) return false;
  return iso.slice(0, 10) === new Date().toISOString().slice(0, 10);
}

function withinDays(iso: string | undefined, days: number) {
  if (!iso) return false;
  return Date.now() - new Date(iso).getTime() < days * 86_400_000;
}

function shortDate(iso: string) {
  const d = new Date(iso);
  return isToday(iso)
    ? d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

export default function DashboardPage() {
  const [data, setData] = useState<HomeData | null>(null);
  const [slowLoad, setSlowLoad] = useState(false);

  useEffect(() => {
    let active = true;
    const cached = readCachedDashboard();
    if (cached) {
      setData(cached);
    }

    const slowTimer = setTimeout(() => {
      if (active) setSlowLoad(true);
    }, 3500);

    const applyAndCache = (next: HomeData) => {
      if (!active) return;
      setData(next);
      writeCachedDashboard(next);
    };

    const loadFallback = async () => {
      if (typeof window !== "undefined" && !localStorage.getItem("auth_token")) return;
      const next: HomeData = cached ?? {
        apps: [],
        readyJobs: 0,
        questions: 0,
        pausedJobs: 0,
        autopilotOn: false,
      };
      await Promise.allSettled([
        api.history.list(100, 0, true).then((apps) => {
          next.apps = Array.isArray(apps) ? apps : [];
          applyAndCache({ ...next });
        }),
        api.jobs.getStats().then((stats) => {
          next.readyJobs = stats?.queued ?? 0;
          applyAndCache({ ...next });
        }),
        api.jobs.getBlockedFields().then((blocked) => {
          next.questions = blocked?.blocked_questions?.length ?? 0;
          next.pausedJobs = blocked?.paused_job_count ?? 0;
          applyAndCache({ ...next });
        }),
        api.jobs.getConfig().then((cfg) => {
          next.autopilotOn = !!cfg?.auto_pilot_enabled;
          applyAndCache({ ...next });
        }),
      ]);
      applyAndCache({ ...next });
    };

    api.jobs
      .getDashboard()
      .then((summary) => {
        applyAndCache(fromSummary(summary));
      })
      .catch(() => loadFallback())
      .finally(() => {
        clearTimeout(slowTimer);
      });

    return () => {
      active = false;
      clearTimeout(slowTimer);
    };
  }, []);

  const loading = data === null;
  const submitted = (data?.apps ?? []).filter((a) => a.status === "submitted" || a.status === "review");
  const today = submitted.filter((a) => isToday(a.created_at)).length;
  const week = submitted.filter((a) => withinDays(a.created_at, 7)).length;
  const toCheck = (data?.apps ?? []).filter((a) => a.status === "review").length;
  const questions = data?.questions ?? 0;
  const pausedJobs = data?.pausedJobs ?? 0;
  const autopilotOn = !!data?.autopilotOn;
  const readyJobs = data?.readyJobs ?? 0;
  const recent = (data?.apps ?? []).slice(0, 6);
  const isNewUser = !loading && (data?.apps.length ?? 0) === 0;

  const dateLabel = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
  const loadingHint = slowLoad ? "Waking up server…" : "Loading…";

  return (
    <div className="space-y-10">
      <header>
        <p className="text-sm text-muted">{dateLabel}</p>
        <h1 className="font-display text-3xl sm:text-4xl font-bold text-ink mt-1">Today</h1>
      </header>

      {/* The check-in: done for you | needs you */}
      <section
        aria-label="Today's summary"
        className="grid md:grid-cols-2 rounded-panel overflow-hidden border border-line"
      >
        <div className="bg-fern-soft p-6 sm:p-8 flex flex-col">
          <h2 className="text-sm font-semibold text-fern-hover">Applied for you today</h2>
          <p className="font-display text-6xl sm:text-7xl font-bold text-fern-hover leading-none mt-3">
            {loading ? "–" : today}
          </p>
          <p className="text-sm text-ink-2 mt-4 max-w-[34ch]">
            {loading
              ? loadingHint
              : autopilotOn
                ? `${week} this week. Autopilot runs at 9:00 and 21:00 UTC on safe job forms.`
                : `${week} this week. Turn on smart autopilot to apply on safe job forms for you.`}
          </p>
          <div className="mt-auto pt-6 flex flex-wrap gap-x-5 gap-y-2 text-sm font-semibold">
            <Link href="/history" className="text-fern-hover underline underline-offset-4 decoration-fern/40 hover:decoration-fern">
              See applications
            </Link>
            {!loading && !autopilotOn && (
              <Link href="/settings" className="text-fern-hover underline underline-offset-4 decoration-fern/40 hover:decoration-fern">
                Turn on autopilot
              </Link>
            )}
          </div>
        </div>

        <div className="bg-marigold-soft p-6 sm:p-8 flex flex-col border-t md:border-t-0 md:border-l border-marigold/40">
          <h2 className="text-sm font-semibold text-marigold-ink">Needs you</h2>
          <p className="font-display text-6xl sm:text-7xl font-bold text-ink leading-none mt-3">
            {loading ? "–" : questions}
          </p>
          <p className="text-sm text-ink-2 mt-4 max-w-[34ch]">
            {loading
              ? loadingHint
              : questions > 0
                ? `${questions === 1 ? "1 question holds" : `${questions} questions hold`} ${pausedJobs} ${pausedJobs === 1 ? "job" : "jobs"}. Answer once, and JobBuddy reuses it on later jobs.`
                : "Nothing is waiting for you. New questions show up here."}
          </p>
          {toCheck > 0 && (
            <p className="text-sm text-ink-2 mt-2">
              {toCheck} {toCheck === 1 ? "application has" : "applications have"} no confirmation yet.{" "}
              <Link href="/history" className="font-semibold text-marigold-ink underline underline-offset-4">
                Check them
              </Link>
            </p>
          )}
          <div className="mt-auto pt-6">
            {questions > 0 ? (
              <Link
                href="/jobs?tab=needs-answer"
                className="inline-flex items-center justify-center h-11 px-5 rounded-control bg-ink text-white text-sm font-semibold hover:bg-ink-2 transition-colors w-full sm:w-auto"
              >
                Answer {questions === 1 ? "1 question" : `${questions} questions`}
              </Link>
            ) : (
              <Link
                href="/jobs"
                className="inline-flex items-center justify-center h-11 px-5 rounded-control border border-ink/20 text-ink text-sm font-semibold hover:bg-surface/60 transition-colors w-full sm:w-auto"
              >
                {readyJobs > 0 ? `Review ${readyJobs} found ${readyJobs === 1 ? "job" : "jobs"}` : "Find jobs"}
              </Link>
            )}
          </div>
        </div>
      </section>

      {/* Recent applications */}
      {!loading && !isNewUser && (
        <section aria-labelledby="recent-heading">
          <div className="flex items-baseline justify-between gap-4 mb-3">
            <h2 id="recent-heading" className="font-display text-xl font-semibold text-ink">Recent applications</h2>
            <Link href="/history" className="text-sm font-semibold text-fern hover:text-fern-hover">
              See all
            </Link>
          </div>
          <ul className="panel divide-y divide-line">
            {recent.map((a) => (
              <li key={a.id}>
                <a
                  href={a.job_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-4 px-4 py-3.5 hover:bg-canvas transition-colors"
                >
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-ink truncate">{a.job_title || "Untitled role"}</p>
                    <p className="text-sm text-muted truncate">{a.company_name || a.platform}</p>
                  </div>
                  <div className="flex flex-col items-end gap-1 shrink-0">
                    <StatusBadge status={a.status} />
                    <span className="text-xs text-muted">{shortDate(a.created_at)}</span>
                  </div>
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Setup — a real sequence, so it is numbered. Shown until the first application. */}
      {isNewUser && (
        <section aria-labelledby="setup-heading" className="panel p-6 sm:p-8">
          <h2 id="setup-heading" className="font-display text-xl font-semibold text-ink">Set up JobBuddy</h2>
          <p className="text-sm text-muted mt-1">About 10 minutes, once.</p>
          <ol className="mt-6 space-y-5">
            {[
              { href: "/profile", action: "Upload your resume", detail: "and save answers to common questions: notice period, expected CTC, work authorization." },
              { href: "/settings", action: "Add your AI key", detail: "so JobBuddy can rate matches and draft answers." },
              { href: "/settings", action: "Choose what to search for", detail: "and turn on smart autopilot for safe job forms." },
              { href: "/extension", action: "Install the browser helper", detail: "for LinkedIn, Naukri and other sites where you must sign in." },
            ].map((step, i) => (
              <li key={step.action} className="flex gap-4">
                <span className="font-display text-2xl font-bold text-fern leading-none w-6 shrink-0 text-right">{i + 1}</span>
                <p className="text-sm text-ink-2 leading-relaxed">
                  <Link href={step.href} className="font-semibold text-ink underline underline-offset-4 decoration-line-2 hover:decoration-fern">
                    {step.action}
                  </Link>{" "}
                  {step.detail}
                </p>
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}
