"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, Application } from "@/lib/api";

interface Stats {
  total: number;
  today: number;
  avgConfidence: number | null;
}

function computeStats(apps: Application[]): Stats {
  const today = new Date().toISOString().slice(0, 10);
  const todayApps = apps.filter((a) => a.created_at?.slice(0, 10) === today);
  const withConf = apps.filter((a) => a.avg_confidence > 0);
  const avg =
    withConf.length > 0
      ? withConf.reduce((sum, a) => sum + a.avg_confidence, 0) / withConf.length
      : null;
  return { total: apps.length, today: todayApps.length, avgConfidence: avg };
}

export default function DashboardPage() {
  const [stats, setStats] = useState<Stats>({ total: 0, today: 0, avgConfidence: null });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.history
      .list(100)
      .then((apps) => setStats(computeStats(apps)))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const statCards = [
    {
      label: "Applied Today",
      value: loading ? "—" : String(stats.today),
      badge: "Today",
      accent: "bg-[#EEF2FF] text-[#4F46E5]",
    },
    {
      label: "Total Applied",
      value: loading ? "—" : String(stats.total),
      badge: "All Time",
      accent: "bg-[#F2ECE1] text-[#57536E]",
    },
    {
      label: "Answer Accuracy",
      value:
        loading || stats.avgConfidence === null
          ? "—"
          : `${Math.round(stats.avgConfidence * 100)}%`,
      badge: "AI Readiness",
      accent: "bg-[#ECFDF5] text-[#059669]",
    },
  ];

  const quickActions = [
    {
      href: "/jobs",
      title: "Find Jobs",
      desc: "Set your job preferences and browse matching roles.",
    },
    {
      href: "/profile",
      title: "My Resume",
      desc: "Upload your resume and save answers to common questions.",
    },
    {
      href: "/chat",
      title: "Ask AI",
      desc: "Ask questions about your resume or add new details.",
    },
  ];

  return (
    <div className="space-y-8">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-3xl font-bold text-[#1E1B2E]">Home</h1>
          <p className="text-sm text-[#57536E] mt-1">
            Everything you need to find jobs and apply faster, in one place.
          </p>
        </div>
        <Link
          href="/jobs"
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#4F46E5] text-white text-xs font-semibold hover:bg-[#4338CA] shadow-sm transition-all self-start sm:self-auto"
        >
          Find Jobs →
        </Link>
      </div>

      {/* Bento Stats */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        {statCards.map((s) => (
          <div key={s.label} className="bento-card rounded-2xl p-5 flex flex-col justify-between">
            <div className="flex items-center justify-between mb-3">
              <p className="text-xs font-semibold uppercase tracking-wider text-[#7E7994]">
                {s.label}
              </p>
              <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${s.accent}`}>
                {s.badge}
              </span>
            </div>
            <p className="font-display text-3xl font-bold text-[#1E1B2E]">{s.value}</p>
          </div>
        ))}
      </div>

      {/* Quick Actions */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        {quickActions.map((q) => (
          <Link
            key={q.href}
            href={q.href}
            className="bento-card rounded-2xl p-5 hover:border-[#4F46E5]/50 hover:-translate-y-0.5 transition-all group"
          >
            <h2 className="font-display font-semibold text-[#1E1B2E] group-hover:text-[#4F46E5] transition-colors">
              {q.title} →
            </h2>
            <p className="text-xs text-[#57536E] mt-1.5 leading-relaxed">{q.desc}</p>
          </Link>
        ))}
      </div>

      {/* Quick Setup Guide */}
      <div className="bento-card rounded-2xl p-6">
        <h2 className="font-display font-semibold text-base text-[#1E1B2E] mb-4">
          Quick Setup (4 Easy Steps)
        </h2>
        <ol className="space-y-3 text-sm text-[#36324A]">
          <li className="flex items-start gap-3">
            <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#EEF2FF] text-xs font-bold text-[#4F46E5]">
              1
            </span>
            <span>
              Go to{" "}
              <Link href="/profile" className="text-[#4F46E5] font-semibold hover:underline">
                My Resume
              </Link>{" "}
              to upload your resume and save answers to common questions (salary, notice period, visa status).
            </span>
          </li>
          <li className="flex items-start gap-3">
            <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#EEF2FF] text-xs font-bold text-[#4F46E5]">
              2
            </span>
            <span>
              Open{" "}
              <Link href="/settings" className="text-[#4F46E5] font-semibold hover:underline">
                Account → Settings
              </Link>{" "}
              to connect your AI assistant key.
            </span>
          </li>
          <li className="flex items-start gap-3">
            <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#EEF2FF] text-xs font-bold text-[#4F46E5]">
              3
            </span>
            <span>
              Install the{" "}
              <Link href="/extension" className="text-[#4F46E5] font-semibold hover:underline">
                Browser Helper
              </Link>{" "}
              so JobBuddy can fill out job forms for you in Chrome.
            </span>
          </li>
          <li className="flex items-start gap-3">
            <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#ECFDF5] text-xs font-bold text-[#059669]">
              4
            </span>
            <span>
              Open any job application — click <strong>AI Fill</strong>, review your answers, and hit Submit.
            </span>
          </li>
        </ol>
      </div>
    </div>
  );
}
