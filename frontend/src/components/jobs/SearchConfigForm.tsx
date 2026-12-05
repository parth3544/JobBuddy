"use client";
import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { api, JobSearchConfig, QueuedJobItem, QueueStats, BlockedFieldsResponse, CareerCatalogResponse } from "@/lib/api";
import { Toggle } from "@/components/Toggle";
import { AIModelQuickSwitcher } from "@/components/AIModelQuickSwitcher";
import { StatusBadge, STATUS_COLORS } from "@/components/StatusBadge";
import { ViewedFilter } from "@/components/ViewedFilter";
import { TagInput, UrlListInput, Button, AlertMessage } from "@/components/ui";
import { formatDate, toUtcMs, detectLevel, LEVEL_LABELS, LEVEL_COLORS, SOURCE_LABELS, VERDICT_STYLE, VERDICT_LABEL } from "@/lib/utils";
import { filterAvailableJobs, sortAvailableJobs, primaryCity, wordMatchScore, toggleInList, splitConfigLocations, SortMode, ViewedFilterMode } from "@/lib/jobFilters";
import { useViewedJobs } from "@/hooks/useViewedJobs";

const EXPERIENCE_OPTIONS = [
  { value: "entry",   label: "Entry" },
  { value: "junior",  label: "Junior" },
  { value: "mid",     label: "Mid" },
  { value: "senior",  label: "Senior" },
  { value: "lead",    label: "Lead" },
];

const JOB_TYPE_OPTIONS = [
  { value: "full-time",   label: "Full-time" },
  { value: "part-time",   label: "Part-time" },
  { value: "contract",    label: "Contract" },
  { value: "internship",  label: "Internship" },
  { value: "freelance",   label: "Freelance" },
];

const PLATFORM_OPTIONS: { value: string; label: string; comingSoon?: boolean; extensionOnly?: boolean; reason?: string }[] = [
  { value: "linkedin",    label: "LinkedIn" },
  { value: "internshala", label: "Internshala" },
  { value: "google",      label: "Google Jobs" },
  { value: "acciojobs",   label: "AccioJobs" },
  { value: "wellfound",   label: "Wellfound" },
  { value: "ycombinator", label: "Y Combinator" },
  { value: "remoteok",    label: "RemoteOK" },
  { value: "himalayas",   label: "Himalayas" },
  { value: "indeed",      label: "Indeed" },
  { value: "naukri",      label: "Naukri" },
];

const POST_SOURCE_TYPES = new Set(["linkedin_post", "linkedin_profile", "google_form", "youtube"]);

const POST_SOURCE_ABBREVIATIONS: Record<string, string> = {
  linkedin_post: "LI",
  linkedin_profile: "LI",
  google_form: "GF",
  youtube: "YT",
};

const CONFIG_LEVEL_MAP: Record<string, string[]> = {
  entry:  ["intern", "junior"],
  junior: ["junior", "intern"],
  mid:    ["mid"],
  senior: ["senior"],
  lead:   ["lead", "principal", "director", "manager"],
};


export function SearchConfigForm({ onSaved }: { onSaved: () => void }) {
  const DEFAULT: JobSearchConfig = {
    keywords: [], location: null, remote_only: false, experience_levels: [],
    max_daily_applies: 5, search_interval_hours: 6, enabled: false,
    salary_min: null, salary_currency: "USD", job_types: [], company_blacklist: [],
    career_page_urls: [], linkedin_post_sources: [], youtube_sources: [],
    auto_pilot_enabled: false, auto_submit_delay: 5,
    autopilot_min_match_score: 4, autopilot_allow_ai_answers: false, autopilot_company_cooldown_days: 30,
    platforms: ["linkedin"],
    search_days: 7,
  };

  const [careerUrlInput, setCareerUrlInput] = useState("");
  const [careerCategoryInput, setCareerCategoryInput] = useState("AI / ML");
  const [careerLabelInput, setCareerLabelInput] = useState("");
  const [scanCategory, setScanCategory] = useState("All");
  const [scanningCareers, setScanningCareers] = useState(false);

  const [form, setForm]       = useState<JobSearchConfig>(DEFAULT);
  const [saving, setSaving]   = useState(false);
  const [msg, setMsg]         = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [loaded, setLoaded]   = useState(false);
  const [serpConfigured, setSerpConfigured]         = useState(false);
  const [wellfoundConfigured, setWellfoundConfigured] = useState(false);
  // null = not loaded yet: do not flash the "token missing" warning before we know.
  const [accioConfigured, setAccioConfigured] = useState<boolean | null>(null);
  const [showAdvanced, setShowAdvanced]               = useState(false);
  const [catalog, setCatalog]                         = useState<CareerCatalogResponse | null>(null);
  const [catalogSearch, setCatalogSearch]             = useState("");
  const [showCatalogList, setShowCatalogList]         = useState(false);

  useEffect(() => {
    api.jobs.getConfig()
      .then((cfg) => { setForm(cfg); setLoaded(true); })
      .catch(() => setLoaded(true));
    api.jobs.getCareerCatalog()
      .then(setCatalog)
      .catch(() => {});
    api.settings.getSerpApi()
      .then((r) => setSerpConfigured(r.configured))
      .catch(() => {});
    api.settings.getWellfoundToken()
      .then((r) => setWellfoundConfigured(r.configured))
      .catch(() => {});
    api.settings.getAccioJobsToken()
      .then((r) => setAccioConfigured(r.configured))
      .catch(() => setAccioConfigured(null));
  }, []);

  function toggleLevel(level: string) {
    setForm((f) => ({ ...f, experience_levels: toggleInList(f.experience_levels, level) }));
  }

  function toggleJobType(type: string) {
    setForm((f) => ({ ...f, job_types: toggleInList(f.job_types, type) }));
  }

  function togglePlatform(platform: string) {
    setForm((f) => ({ ...f, platforms: toggleInList(f.platforms ?? ["linkedin"], platform) }));
  }

  function toggleCareerPackage(pkgId: string) {
    if (!catalog) return;
    const allIds = catalog.packages.map((p) => p.id);
    const current = form.career_page_packages ?? allIds;
    const next = toggleInList(current, pkgId);
    setForm((f) => ({ ...f, career_page_packages: next }));
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (form.keywords.length === 0) {
      setMsg({ type: "err", text: "Add at least one keyword before saving." });
      return;
    }
    setSaving(true); setMsg(null);
    try {
      const saved = await api.jobs.saveConfig(form);
      setForm(saved);
      setMsg({ type: "ok", text: `Config saved — background search started. Auto-search is ${saved.enabled ? "ON" : "OFF"}. Auto-pilot is ${saved.auto_pilot_enabled ? "ON" : "OFF"}.` });
      onSaved();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Save failed." });
    } finally {
      setSaving(false);
    }
  }

  if (!loaded) {
    return (
      <div className="space-y-6 animate-pulse" aria-busy="true" aria-label="Loading search settings">
        <div className="h-14 bg-gray-100 rounded-lg border border-gray-200" />
        <div className="bg-white rounded-lg border border-gray-200 p-6 space-y-4">
          <div className="h-4 bg-gray-200 rounded w-40" />
          <div className="h-10 bg-gray-100 rounded-lg w-full" />
          <div className="h-10 bg-gray-100 rounded-lg w-2/3" />
          <div className="flex gap-2">
            <div className="h-7 bg-gray-100 rounded-full w-16" />
            <div className="h-7 bg-gray-100 rounded-full w-16" />
            <div className="h-7 bg-gray-100 rounded-full w-16" />
          </div>
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={handleSave} className="space-y-8">
      <AIModelQuickSwitcher />

      {/* ── Section 1: What to search ── */}
      <div className="bg-white rounded-lg border border-gray-200 p-6 space-y-6">
        <h3 className="text-sm font-semibold text-gray-800 border-b border-gray-100 pb-3">What to Search For</h3>

        <TagInput
          label="Search Keywords"
          hint='Each phrase is searched as a separate query, e.g. "python developer", "backend engineer".'
          placeholder="python backend developer"
          tags={form.keywords}
          onAdd={(kw) => setForm((f) => ({ ...f, keywords: [...f.keywords, kw] }))}
          onRemove={(kw) => setForm((f) => ({ ...f, keywords: f.keywords.filter((k) => k !== kw) }))}
          tagColor="blue"
        />

        <div className="space-y-4">
          <TagInput
            label="Locations"
            hint='Add one or more cities, states, or countries (e.g. "Bengaluru", "Gurugram", "San Francisco, CA"). Leave empty for any location.'
            placeholder="Bengaluru, India"
            tags={splitConfigLocations(form.location)}
            onAdd={(loc) => {
              const existing = splitConfigLocations(form.location);
              if (existing.some((x) => x.toLowerCase() === loc.toLowerCase())) return;
              setForm((f) => ({ ...f, location: [...existing, loc].join("; ") }));
            }}
            onRemove={(loc) => {
              const next = splitConfigLocations(form.location).filter((x) => x !== loc);
              setForm((f) => ({ ...f, location: next.length ? next.join("; ") : null }));
            }}
            tagColor="blue"
          />
          <div>
            <label className="flex items-center gap-2 cursor-pointer text-sm text-gray-700 select-none">
              <input
                type="checkbox"
                checked={form.remote_only}
                onChange={(e) => setForm((f) => ({ ...f, remote_only: e.target.checked }))}
                className="rounded"
              />
              Remote only
            </label>
          </div>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">Experience Level</label>
          <div className="flex flex-wrap gap-2">
            {EXPERIENCE_OPTIONS.map(({ value, label }) => {
              const active = form.experience_levels.includes(value);
              return (
                <button key={value} type="button" onClick={() => toggleLevel(value)}
                  className={`px-3 py-1 rounded-full text-xs font-medium border transition-colors ${active ? "bg-blue-600 text-white border-blue-600" : "bg-white text-gray-600 border-gray-300 hover:border-blue-400"}`}>
                  {label}
                </button>
              );
            })}
          </div>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">Job Type</label>
          <div className="flex flex-wrap gap-2">
            {JOB_TYPE_OPTIONS.map(({ value, label }) => {
              const active = form.job_types.includes(value);
              return (
                <button key={value} type="button" onClick={() => toggleJobType(value)}
                  className={`px-3 py-1 rounded-full text-xs font-medium border transition-colors ${active ? "bg-purple-600 text-white border-purple-600" : "bg-white text-gray-600 border-gray-300 hover:border-purple-400"}`}>
                  {label}
                </button>
              );
            })}
          </div>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">Minimum Annual Salary</label>
          <div className="flex items-center gap-2">
            <div className="flex rounded-lg border border-gray-300 overflow-hidden text-sm font-medium">
              {(["USD", "INR"] as const).map((cur) => (
                <button key={cur} type="button"
                  onClick={() => setForm((f) => ({ ...f, salary_currency: cur }))}
                  className={`px-3 py-2 transition-colors ${(form.salary_currency ?? "USD") === cur ? "bg-blue-600 text-white" : "bg-white text-gray-600 hover:bg-gray-50"}`}>
                  {cur === "USD" ? "$ USD" : "₹ INR"}
                </button>
              ))}
            </div>
            <div className="relative">
              <span className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400 text-sm select-none">
                {(form.salary_currency ?? "USD") === "INR" ? "₹" : "$"}
              </span>
              <input type="number" min={0}
                step={(form.salary_currency ?? "USD") === "INR" ? 50000 : 1000}
                value={form.salary_min ?? ""}
                onChange={(e) => setForm((f) => ({ ...f, salary_min: e.target.value ? Number(e.target.value) : null }))}
                placeholder={(form.salary_currency ?? "USD") === "INR" ? "800000" : "80000"}
                className="pl-7 pr-3 py-2 w-40 border border-gray-300 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <span className="text-sm text-gray-400">/ year</span>
          </div>
          <p className="text-xs text-gray-400 mt-1">
            Leave blank to apply to all salaries.
            {(form.salary_currency ?? "USD") === "INR" && form.salary_min
              ? ` ≈ $${Math.round(form.salary_min / 83).toLocaleString()} USD`
              : (form.salary_currency ?? "USD") === "USD" && form.salary_min
              ? ` ≈ ₹${Math.round(form.salary_min * 83).toLocaleString()} INR`
              : ""}
          </p>
        </div>
      </div>

      {/* ── Section 2: Where to search ── */}
      <div className="bg-white rounded-lg border border-gray-200 p-6 space-y-6">
        <h3 className="text-sm font-semibold text-gray-800 border-b border-gray-100 pb-3">Where to Search</h3>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-2">Search Platforms</label>
          <p className="text-xs text-gray-400 mb-3">
            The backend auto-searches enabled platforms using your keywords and filters.
            Platforms marked <em>(extension only)</em> block bots — browse those sites manually
            and use the extension&apos;s Queue button to add jobs.
          </p>
          <div className="flex flex-wrap gap-2">
            {PLATFORM_OPTIONS.map(({ value, label, comingSoon, reason }) => {
              const active = (form.platforms ?? ["linkedin"]).includes(value);
              return (
                <button key={value} type="button"
                  onClick={() => !comingSoon && togglePlatform(value)}
                  disabled={comingSoon}
                  title={comingSoon ? reason : undefined}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                    comingSoon ? "bg-gray-50 text-gray-400 border-gray-200 cursor-not-allowed"
                    : active ? "bg-indigo-600 text-white border-indigo-600"
                    : "bg-white text-gray-600 border-gray-300 hover:border-indigo-400"
                  }`}>
                  {label}
                  {comingSoon && <span className="text-[10px] text-gray-400 ml-1">(coming soon)</span>}
                </button>
              );
            })}
          </div>
          {(form.platforms?.includes("google") || form.platforms?.includes("indeed")) && !serpConfigured && (
            <p className="text-xs text-amber-700 mt-3 p-2.5 bg-amber-50 border border-amber-200 rounded-control">
              Google Jobs and Indeed hit CAPTCHA/Cloudflare in background runs without a SerpAPI key and will be skipped automatically until configured.{" "}
              <Link href="/settings?tab=keys" className="underline font-medium">Configure SerpAPI in AI &amp; Keys</Link> or use the Chrome extension.
            </p>
          )}
          {form.platforms?.includes("acciojobs") && accioConfigured === false && (
            <p className="text-xs text-amber-700 mt-2 p-2.5 bg-amber-50 border border-amber-200 rounded-control">
              AccioJobs requires a session token for background search and is skipped automatically if none is saved.{" "}
              <Link href="/settings?tab=cookies" className="underline font-medium">Configure in Platform Cookies</Link>.
            </p>
          )}
          {form.platforms?.includes("wellfound") && !wellfoundConfigured && (
            <p className="text-xs text-amber-700 mt-2 p-2.5 bg-amber-50 border border-amber-200 rounded-control">
              Wellfound requires a session cookie or Bearer token from your browser.{" "}
              <Link href="/settings?tab=cookies" className="underline font-medium">Configure it in Platform Cookies</Link>.
            </p>
          )}
        </div>

        {/* Career Page Packages (~250+ predefined Indian & Global companies) */}
        {catalog && (
          <div className="pt-4 border-t border-gray-100 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <label className="block text-sm font-medium text-gray-700">
                  Predefined Career Page Packages ({catalog.total} companies)
                </label>
                <p className="text-xs text-gray-400">
                  Included automatically for every user — jobs are filtered strictly by your keywords and location.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setForm((f) => ({ ...f, career_page_packages: null }))}
                  className="text-xs text-indigo-600 hover:underline font-medium"
                >
                  Select All
                </button>
                <button
                  type="button"
                  onClick={() => setShowCatalogList((s) => !s)}
                  className="text-xs border border-gray-300 rounded-lg px-2.5 py-1 text-gray-700 hover:bg-gray-50"
                >
                  {showCatalogList ? "Hide Companies" : "Browse Companies"}
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {(catalog.packages ?? []).map((pkg) => {
                const active = form.career_page_packages == null || form.career_page_packages.includes(pkg.id);
                return (
                  <button
                    key={pkg.id}
                    type="button"
                    onClick={() => toggleCareerPackage(pkg.id)}
                    className={`text-left p-3 rounded-control border transition-colors ${
                      active
                        ? "bg-indigo-50/70 border-indigo-400 text-indigo-950"
                        : "bg-white border-gray-200 text-gray-600 hover:border-gray-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold">{pkg.label}</span>
                      <span className="text-[11px] px-2 py-0.5 rounded-full bg-white border border-gray-200 font-medium">
                        {pkg.count}
                      </span>
                    </div>
                    <p className="text-[11px] text-gray-500 mt-1 line-clamp-2">{pkg.description}</p>
                  </button>
                );
              })}
            </div>

            {showCatalogList && (
              <div className="border border-gray-200 rounded-control p-3 bg-gray-50 space-y-2">
                <input
                  type="text"
                  value={catalogSearch}
                  onChange={(e) => setCatalogSearch(e.target.value)}
                  placeholder="Search predefined companies (e.g., Eternal, Groww, Razorpay, Konrad)…"
                  className="w-full border border-gray-300 rounded-lg px-3 py-1.5 text-xs bg-white"
                />
                <div className="max-h-52 overflow-y-auto divide-y divide-gray-100 bg-white rounded-lg border border-gray-200">
                  {catalog.entries
                    .filter((e) => {
                      const q = catalogSearch.trim().toLowerCase();
                      return !q || e.company.toLowerCase().includes(q) || e.url.toLowerCase().includes(q);
                    })
                    .slice(0, 80)
                    .map((e) => (
                      <div key={e.url} className="flex items-center justify-between gap-2 px-3 py-1.5 text-xs">
                        <span className="font-medium text-gray-800">{e.company}</span>
                        <span className="text-gray-400 truncate max-w-[220px]">{e.url}</span>
                      </div>
                    ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Custom Career Pages — always visible alongside predefined packages */}
        <div className="space-y-3 rounded-control border border-gray-200 p-4 bg-white">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <label className="block text-sm font-medium text-gray-700">Your Custom Career Pages</label>
              <p className="text-xs text-gray-400">
                Add your own company career URLs (Greenhouse, Lever, Ashby, or any careers page) and organize them by category.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <select
                value={scanCategory}
                onChange={(e) => setScanCategory(e.target.value)}
                className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs"
              >
                <option value="All">All Categories</option>
                {Array.from(
                  new Set([
                    ...(form.career_categories ?? []),
                    ...((form.career_pages ?? []).map((p) => p.category)),
                  ])
                ).map((cat) => (
                  <option key={cat} value={cat}>{cat}</option>
                ))}
              </select>
              <button
                type="button"
                disabled={scanningCareers}
                onClick={async () => {
                  setScanningCareers(true);
                  setMsg(null);
                  try {
                    const res = await api.jobs.scanCareers(scanCategory);
                    setMsg({ type: "ok", text: res.message });
                  } catch (err) {
                    setMsg({ type: "err", text: err instanceof Error ? err.message : "Scan failed." });
                  } finally {
                    setScanningCareers(false);
                  }
                }}
                className="rounded-lg bg-fern px-3 py-1.5 text-xs font-semibold text-white hover:bg-fern-hover disabled:opacity-50"
              >
                {scanningCareers ? "Scanning..." : "Scan Career Pages"}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-12">
            <input
              type="url"
              value={careerUrlInput}
              onChange={(e) => setCareerUrlInput(e.target.value)}
              placeholder="https://boards.greenhouse.io/company"
              className="sm:col-span-5 rounded-lg border border-gray-200 px-3 py-1.5 text-sm"
            />
            <input
              type="text"
              value={careerLabelInput}
              onChange={(e) => setCareerLabelInput(e.target.value)}
              placeholder="Company name (optional)"
              className="sm:col-span-3 rounded-lg border border-gray-200 px-3 py-1.5 text-sm"
            />
            <select
              value={careerCategoryInput}
              onChange={(e) => setCareerCategoryInput(e.target.value)}
              className="sm:col-span-2 rounded-lg border border-gray-200 px-2.5 py-1.5 text-sm"
            >
              <option value="AI / ML">AI / ML</option>
              <option value="FinTech">FinTech</option>
              <option value="Developer Tools">Developer Tools</option>
              <option value="SaaS">SaaS</option>
              <option value="Startup">Startup</option>
              <option value="General">General</option>
            </select>
            <button
              type="button"
              onClick={() => {
                const u = careerUrlInput.trim();
                if (!u) return;
                setForm((f) => {
                  const pages = f.career_pages ?? f.career_page_urls.map((url) => ({ url, category: "General" }));
                  if (pages.some((p) => p.url === u)) return f;
                  const nextPages = [...pages, { url: u, category: careerCategoryInput, label: careerLabelInput.trim() || null }];
                  return {
                    ...f,
                    career_pages: nextPages,
                    career_page_urls: nextPages.map((p) => p.url),
                  };
                });
                setCareerUrlInput("");
                setCareerLabelInput("");
              }}
              className="sm:col-span-2 rounded-lg border border-gray-300 bg-gray-50 px-3 py-1.5 text-xs font-semibold text-gray-800 hover:bg-gray-100"
            >
              + Add
            </button>
          </div>

          {(form.career_pages ?? []).length > 0 && (
            <div className="flex flex-wrap gap-2 pt-1">
              {(form.career_pages ?? []).map((p) => (
                <span
                  key={p.url}
                  className="inline-flex items-center gap-1.5 rounded-full border border-gray-200 bg-gray-50 px-3 py-1 text-xs"
                >
                  <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-800">
                    {p.category}
                  </span>
                  <span className="max-w-[200px] truncate text-gray-700" title={p.url}>
                    {p.label || p.url}
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setForm((f) => {
                        const nextPages = (f.career_pages ?? []).filter((x) => x.url !== p.url);
                        return {
                          ...f,
                          career_pages: nextPages,
                          career_page_urls: nextPages.map((x) => x.url),
                        };
                      })
                    }
                    className="text-gray-400 hover:text-red-600"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Progressive disclosure: Advanced Sources & Blacklist */}
        <div className="pt-2 border-t border-gray-100">
          <button
            type="button"
            onClick={() => setShowAdvanced((s) => !s)}
            className="w-full flex items-center justify-between py-2 text-left text-sm font-medium text-ink hover:text-fern transition-colors"
          >
            <span className="flex items-center gap-2">
              <span>Advanced Sources &amp; Blacklist</span>
              {(form.company_blacklist.length +
                (form.linkedin_post_sources?.length ?? 0) +
                (form.youtube_sources?.length ?? 0)) > 0 && (
                <span className="px-2 py-0.5 rounded-full bg-fern-soft text-[11px] font-semibold text-fern">
                  {form.company_blacklist.length +
                    (form.linkedin_post_sources?.length ?? 0) +
                    (form.youtube_sources?.length ?? 0)}{" "}
                  configured
                </span>
              )}
            </span>
            <span className="text-xs text-muted">{showAdvanced ? "Hide ▲" : "Optional ▼"}</span>
          </button>

          {showAdvanced && (
            <div className="mt-4 space-y-5 pl-1">
              <TagInput
                label="Company Blacklist"
                hint="Jobs from these companies are automatically skipped."
                placeholder="Company name"
                tags={form.company_blacklist}
                onAdd={(c) => setForm((f) => ({ ...f, company_blacklist: [...f.company_blacklist, c] }))}
                onRemove={(c) => setForm((f) => ({ ...f, company_blacklist: f.company_blacklist.filter((x) => x !== c) }))}
                tagColor="red"
              />

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 mb-1">Job Post Sources</label>
                  <p className="text-xs text-gray-400 mb-4">
                    Monitor LinkedIn profiles and YouTube channels that regularly share job openings.
                    The backend also auto-searches LinkedIn posts and Google Forms for hiring signals (past 24h, 10 pages deep).
                  </p>
                </div>
                <UrlListInput
                  label="LinkedIn Profiles to monitor"
                  hint="Recent activity URL of profiles that share openings, e.g. linkedin.com/in/username/recent-activity/all/"
                  placeholder="https://linkedin.com/in/username/recent-activity/all/"
                  urls={form.linkedin_post_sources ?? []}
                  onAdd={(u) => setForm((f) => ({ ...f, linkedin_post_sources: Array.from(new Set([...(f.linkedin_post_sources ?? []), u])) }))}
                  onRemove={(u) => setForm((f) => ({ ...f, linkedin_post_sources: (f.linkedin_post_sources ?? []).filter((x) => x !== u) }))}
                  badge="LI"
                />
                <UrlListInput
                  label="YouTube Channels to monitor"
                  hint="Channels that share job openings or hiring announcements."
                  placeholder="https://youtube.com/@channelname"
                  urls={form.youtube_sources ?? []}
                  onAdd={(u) => setForm((f) => ({ ...f, youtube_sources: Array.from(new Set([...(f.youtube_sources ?? []), u])) }))}
                  onRemove={(u) => setForm((f) => ({ ...f, youtube_sources: (f.youtube_sources ?? []).filter((x) => x !== u) }))}
                  badge="YT"
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Section 3: Limits & automation ── */}
      <div className="bg-white rounded-lg border border-gray-200 p-6 space-y-5">
        <h3 className="text-sm font-semibold text-gray-800 border-b border-gray-100 pb-3">Limits & Automation</h3>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Max applies / day</label>
            <input type="number" min={1} max={50} value={form.max_daily_applies}
              onChange={(e) => setForm((f) => ({ ...f, max_daily_applies: Number(e.target.value) }))}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Search every (hours)</label>
            <input type="number" min={1} max={24} value={form.search_interval_hours}
              onChange={(e) => setForm((f) => ({ ...f, search_interval_hours: Number(e.target.value) }))}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Look back (days)</label>
            <input type="number" min={1} max={30} value={form.search_days ?? 7}
              onChange={(e) => setForm((f) => ({ ...f, search_days: Number(e.target.value) }))}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
          </div>
        </div>

        <div className="flex items-center justify-between p-4 bg-gray-50 rounded-lg border border-gray-200">
          <div>
            <p className="text-sm font-medium text-gray-900">Auto-search</p>
            <p className="text-xs text-gray-500 mt-0.5">
              Searches {(form.platforms ?? ["linkedin"]).map((p) => SOURCE_LABELS[p] ?? p).join(", ")} every {form.search_interval_hours}h and queues matching jobs.
            </p>
          </div>
          <Toggle checked={form.enabled} onChange={(v) => setForm((f) => ({ ...f, enabled: v }))} />
        </div>

        <div className={`flex items-center justify-between p-4 rounded-lg border ${form.auto_pilot_enabled ? "bg-blue-50 border-blue-200" : "bg-gray-50 border-gray-200"}`}>
          <div className="flex-1 mr-4">
            <p className="text-sm font-medium text-gray-900">Smart autopilot</p>
            <p className="text-xs text-gray-500 mt-0.5">
              Twice a day (9:00 and 21:00 UTC), JobBuddy applies on its own only where it is safe:
              public forms (Greenhouse, Lever, Ashby, Google Forms), a strong match, and answers from
              your profile or approved Q&amp;A. Everything else waits for you, marked &ldquo;Needs you&rdquo;.
            </p>
            {form.auto_pilot_enabled && (
              <div className="mt-3 space-y-3">
                <label className="flex items-center gap-3 text-xs text-gray-600">
                  <span className="w-44 shrink-0">Minimum match: <strong>{form.autopilot_min_match_score ?? 4}/5</strong></span>
                  <input type="range" min={1} max={5} value={form.autopilot_min_match_score ?? 4}
                    onChange={(e) => setForm((f) => ({ ...f, autopilot_min_match_score: Number(e.target.value) }))}
                    className="w-28" />
                </label>
                <label className="flex items-center gap-3 text-xs text-gray-600">
                  <span className="w-44 shrink-0">Skip a company for</span>
                  <select value={form.autopilot_company_cooldown_days ?? 30}
                    onChange={(e) => setForm((f) => ({ ...f, autopilot_company_cooldown_days: Number(e.target.value) }))}
                    className="border border-gray-300 rounded px-2 py-1 text-xs">
                    <option value={0}>Off</option>
                    <option value={7}>7 days</option>
                    <option value={14}>14 days</option>
                    <option value={30}>30 days</option>
                    <option value={60}>60 days</option>
                    <option value={90}>90 days</option>
                  </select>
                  <span>after an application</span>
                </label>
                <label className="flex items-start gap-2 text-xs text-gray-600">
                  <input type="checkbox" className="mt-0.5"
                    checked={form.autopilot_allow_ai_answers ?? false}
                    onChange={(e) => setForm((f) => ({ ...f, autopilot_allow_ai_answers: e.target.checked }))} />
                  <span>
                    Let autopilot send new AI answers when it is very sure (90%+).
                    Off: new AI answers wait in Needs Answer for your one-click approval.
                  </span>
                </label>
              </div>
            )}
          </div>
          <Toggle checked={form.auto_pilot_enabled} onChange={(v) => setForm((f) => ({ ...f, auto_pilot_enabled: v }))} color="blue" />
        </div>
      </div>

      <AlertMessage msg={msg} />

      <div>
        <Button type="submit" loading={saving} loadingText="Saving...">Save Config</Button>
      </div>
    </form>
  );
}

// ─── Needs Answer panel ────────────────────────────────────────────────────────

