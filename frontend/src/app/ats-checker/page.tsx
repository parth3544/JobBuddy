"use client";
/**
 * Public ATS Score Checker page — works with zero login required.
 * When signed in, also offers a one-click shortcut to load the user's saved profile resume.
 */
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { api, ATSScoreCheckResult } from "@/lib/api";
import { JobBuddyLogo } from "@/components/JobBuddyLogo";

type InputMode = "pdf" | "text";

const PILLAR_BAR_COLORS: Record<string, string> = {
  strong: "bg-[#10B981]",
  fair: "bg-amber-500",
  weak: "bg-rose-500",
};

const PILLAR_BADGE_COLORS: Record<string, string> = {
  strong: "bg-[#ECFDF5] text-emerald-700 border-emerald-200",
  fair: "bg-amber-50 text-amber-700 border-amber-200",
  weak: "bg-rose-50 text-rose-700 border-rose-200",
};

const PRIORITY_BADGE_COLORS: Record<string, string> = {
  high: "bg-rose-50 text-rose-700 border-rose-200",
  medium: "bg-amber-50 text-amber-700 border-amber-200",
  low: "bg-[#F2ECE1] text-[#57536E] border-[#E5DEC9]",
};

function scoreAccentColor(score: number): string {
  if (score >= 85) return "text-emerald-600";
  if (score >= 70) return "text-[#4F46E5]";
  if (score >= 50) return "text-amber-600";
  return "text-rose-600";
}

export default function AtsCheckerPage() {
  const [inputMode, setInputMode] = useState<InputMode>("pdf");
  const [file, setFile] = useState<File | null>(null);
  const [resumeText, setResumeText] = useState("");
  const [jobDescription, setJobDescription] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadingSaved, setLoadingSaved] = useState(false);
  const [hasToken, setHasToken] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ATSScoreCheckResult | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setHasToken(Boolean(localStorage.getItem("auth_token")));
  }, []);

  async function handleLoadSavedResume() {
    setError("");
    setLoadingSaved(true);
    try {
      const profile = await api.profile.get();
      if (!profile.resume_text?.trim()) {
        setError("Your saved profile has no resume text yet. Upload a PDF or paste your resume below.");
        return;
      }
      setInputMode("text");
      setFile(null);
      setResumeText(profile.resume_text);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load saved resume");
    } finally {
      setLoadingSaved(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");

    if (inputMode === "pdf" && !file) {
      setError("Choose a PDF resume file or switch to Paste Text.");
      return;
    }
    if (inputMode === "text" && resumeText.trim().length < 50) {
      setError("Paste at least 50 characters of resume text.");
      return;
    }

    setLoading(true);
    try {
      const res = await api.ats.check({
        file: inputMode === "pdf" ? file : null,
        resumeText: inputMode === "text" ? resumeText : undefined,
        jobDescription,
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "ATS check failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-8">
      {/* Public Header (only shown when unauthenticated; NavBar handles signed-in view) */}
      {!hasToken && (
        <header className="flex items-center justify-between pb-2">
          <Link href="/" aria-label="JobBuddy home">
            <JobBuddyLogo size="md" />
          </Link>
          <div className="flex items-center gap-3">
            <Link
              href="/login"
              className="text-sm font-medium text-[#57536E] hover:text-[#1E1B2E] px-3 py-1.5 rounded-xl transition-colors"
            >
              Sign in
            </Link>
            <Link
              href="/login"
              className="bg-[#4F46E5] text-white px-4 py-2 rounded-xl text-sm font-semibold hover:bg-[#4338CA] shadow-sm transition-all"
            >
              Get started
            </Link>
          </div>
        </header>
      )}

      {/* Hero Title */}
      <section className="space-y-3">
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#FFFDF9] border border-[#E5DEC9] text-xs font-semibold text-[#57536E]">
          <span className="h-2 w-2 rounded-full bg-[#10B981]" />
          No login required · Instant &amp; private (nothing saved)
        </div>
        <h1 className="font-display text-3xl sm:text-4xl font-bold text-[#1E1B2E]">
          ATS Score Checker
        </h1>
        <p className="text-sm sm:text-base text-[#57536E] max-w-2xl">
          Check how Applicant Tracking Systems parse your resume, measure keyword and seniority
          alignment against any job description, and get prioritized fixes in seconds.
        </p>
      </section>

      {/* Main Checker Workspace */}
      <div className="grid lg:grid-cols-12 gap-6 items-start">
        {/* Left: Form */}
        <form
          onSubmit={handleSubmit}
          className="lg:col-span-5 bento-card rounded-2xl p-6 space-y-5"
        >
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="inline-flex rounded-xl bg-[#F2ECE1] p-1 border border-[#E5DEC9]">
              <button
                type="button"
                onClick={() => setInputMode("pdf")}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                  inputMode === "pdf"
                    ? "bg-[#FFFDF9] text-[#1E1B2E] shadow-sm"
                    : "text-[#57536E] hover:text-[#1E1B2E]"
                }`}
              >
                Upload PDF
              </button>
              <button
                type="button"
                onClick={() => setInputMode("text")}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                  inputMode === "text"
                    ? "bg-[#FFFDF9] text-[#1E1B2E] shadow-sm"
                    : "text-[#57536E] hover:text-[#1E1B2E]"
                }`}
              >
                Paste Text
              </button>
            </div>

            {hasToken && (
              <button
                type="button"
                onClick={handleLoadSavedResume}
                disabled={loadingSaved}
                className="text-xs font-semibold text-[#4F46E5] hover:text-[#4338CA] px-2.5 py-1.5 rounded-lg hover:bg-[#EEF2FF] transition-colors disabled:opacity-50"
              >
                {loadingSaved ? "Loading..." : "Use my saved resume"}
              </button>
            )}
          </div>

          {inputMode === "pdf" ? (
            <div>
              <label
                htmlFor="ats-pdf-input"
                className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-2"
              >
                Resume PDF (max 5 MB)
              </label>
              <div
                onClick={() => fileInputRef.current?.click()}
                className="cursor-pointer rounded-2xl border-2 border-dashed border-[#D4CBB3] bg-[#FAF7F2] hover:border-[#4F46E5]/50 hover:bg-[#EEF2FF]/30 transition-colors p-6 text-center"
              >
                <input
                  id="ats-pdf-input"
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,application/pdf"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                  className="sr-only"
                />
                <p className="text-sm font-semibold text-[#1E1B2E]">
                  {file ? file.name : "Click to choose a PDF resume"}
                </p>
                <p className="text-xs text-[#7E7994] mt-1">
                  {file
                    ? `${(file.size / 1024).toFixed(0)} KB selected`
                    : "Text-based PDFs work best (scanned images are flagged)"}
                </p>
              </div>
            </div>
          ) : (
            <div>
              <label
                htmlFor="ats-resume-text"
                className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-2"
              >
                Resume Text
              </label>
              <textarea
                id="ats-resume-text"
                rows={9}
                value={resumeText}
                onChange={(e) => setResumeText(e.target.value)}
                placeholder="Paste your full resume text (contact info, summary, skills, experience, education)..."
                className="w-full rounded-xl border border-[#D4CBB3] bg-[#FFFDF9] px-3.5 py-2.5 text-sm text-[#1E1B2E] placeholder:text-[#7E7994] focus:outline-none focus:ring-2 focus:ring-[#4F46E5]/30 focus:border-[#4F46E5]"
              />
            </div>
          )}

          <div>
            <div className="flex items-center justify-between mb-2">
              <label
                htmlFor="ats-jd-input"
                className="block text-xs font-semibold uppercase tracking-wider text-[#57536E]"
              >
                Job Description
              </label>
              <span className="text-[11px] text-[#7E7994]">Optional</span>
            </div>
            <textarea
              id="ats-jd-input"
              rows={6}
              value={jobDescription}
              onChange={(e) => setJobDescription(e.target.value)}
              placeholder="Paste the target job description for keyword & seniority matching — or leave blank for a general ATS audit."
              className="w-full rounded-xl border border-[#D4CBB3] bg-[#FFFDF9] px-3.5 py-2.5 text-sm text-[#1E1B2E] placeholder:text-[#7E7994] focus:outline-none focus:ring-2 focus:ring-[#4F46E5]/30 focus:border-[#4F46E5]"
            />
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-xs font-medium text-rose-700"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full bg-[#4F46E5] hover:bg-[#4338CA] text-white font-semibold text-sm py-3 px-4 rounded-xl shadow-sm transition-all disabled:opacity-60"
          >
            {loading ? "Analyzing Resume..." : "Check ATS Score"}
          </button>
        </form>

        {/* Right: Results */}
        <div className="lg:col-span-7 space-y-5">
          {!result ? (
            <div className="bento-card rounded-2xl p-8 text-center space-y-3">
              <h2 className="font-display text-lg font-semibold text-[#1E1B2E]">
                Ready to inspect your resume
              </h2>
              <p className="text-sm text-[#57536E] max-w-md mx-auto">
                Upload a PDF or paste your resume on the left. Add a job description for full
                keyword gap analysis, or run a standalone ATS readiness check.
              </p>
              <div className="grid sm:grid-cols-3 gap-3 pt-4 text-left">
                <div className="rounded-xl bg-[#FAF7F2] border border-[#E5DEC9] p-3.5">
                  <p className="text-xs font-semibold text-[#1E1B2E]">Keyword Match</p>
                  <p className="text-[11px] text-[#7E7994] mt-1">
                    Alias-aware matching (e.g., Postgres ↔ PostgreSQL, K8s ↔ Kubernetes).
                  </p>
                </div>
                <div className="rounded-xl bg-[#FAF7F2] border border-[#E5DEC9] p-3.5">
                  <p className="text-xs font-semibold text-[#1E1B2E]">Impact &amp; Structure</p>
                  <p className="text-[11px] text-[#7E7994] mt-1">
                    Checks quantified metrics, action verbs, and standard ATS headings.
                  </p>
                </div>
                <div className="rounded-xl bg-[#FAF7F2] border border-[#E5DEC9] p-3.5">
                  <p className="text-xs font-semibold text-[#1E1B2E]">PDF Parseability</p>
                  <p className="text-[11px] text-[#7E7994] mt-1">
                    Flags scanned pages, table clutter, and encoding issues.
                  </p>
                </div>
              </div>
            </div>
          ) : (
            <>
              {/* Score Header */}
              <div className="bento-card rounded-2xl p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="flex items-center gap-5">
                  <div className="h-20 w-20 rounded-2xl bg-[#FAF7F2] border border-[#E5DEC9] flex flex-col items-center justify-center shrink-0">
                    <span className={`font-display text-3xl font-bold ${scoreAccentColor(result.overall_score)}`}>
                      {result.overall_score}
                    </span>
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-[#7E7994]">
                      / 100
                    </span>
                  </div>
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-display text-xl font-bold text-[#1E1B2E]">
                        {result.grade}
                      </span>
                      <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-[#EEF2FF] text-[#4F46E5]">
                        {result.mode === "jd_match" ? "JD Match" : "General Audit"}
                      </span>
                    </div>
                    <p className="text-xs text-[#57536E] mt-1.5">
                      {result.parsed_summary.word_count} words
                      {result.parsed_summary.page_count !== null
                        ? ` · ${result.parsed_summary.page_count} page(s)`
                        : ""}
                      {result.parsed_summary.years_of_experience !== null
                        ? ` · ~${result.parsed_summary.years_of_experience} yrs experience detected`
                        : ""}
                    </p>
                  </div>
                </div>
              </div>

              {/* Pillar Breakdown */}
              <div className="bento-card rounded-2xl p-6 space-y-4">
                <h2 className="font-display text-base font-semibold text-[#1E1B2E]">
                  Score Breakdown
                </h2>
                <div className="space-y-4">
                  {result.pillars.map((pillar) => {
                    const pct = Math.round((pillar.score / pillar.max_score) * 100);
                    return (
                      <div key={pillar.key} className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-[#1E1B2E]">{pillar.label}</span>
                            <span
                              className={`px-2 py-0.5 rounded-full border text-[10px] font-semibold capitalize ${
                                PILLAR_BADGE_COLORS[pillar.status] ?? PILLAR_BADGE_COLORS.fair
                              }`}
                            >
                              {pillar.status}
                            </span>
                          </div>
                          <span className="font-mono font-semibold text-[#36324A]">
                            {pillar.score} / {pillar.max_score}
                          </span>
                        </div>
                        <div className="h-2 rounded-full bg-[#F2ECE1] overflow-hidden">
                          <div
                            className={`h-full rounded-full transition-all ${
                              PILLAR_BAR_COLORS[pillar.status] ?? "bg-[#4F46E5]"
                            }`}
                            style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
                          />
                        </div>
                        {pillar.findings.length > 0 && (
                          <ul className="text-xs text-[#57536E] space-y-0.5 pl-1">
                            {pillar.findings.map((f, i) => (
                              <li key={i}>• {f}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Keywords */}
              {(result.matched_keywords.length > 0 || result.missing_keywords.length > 0) && (
                <div className="bento-card rounded-2xl p-6 space-y-4">
                  <h2 className="font-display text-base font-semibold text-[#1E1B2E]">
                    Keywords &amp; Skills
                  </h2>
                  {result.missing_keywords.length > 0 && (
                    <div className="space-y-2">
                      <p className="text-xs font-semibold uppercase tracking-wider text-rose-700">
                        Missing from Resume ({result.missing_keywords.length})
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {result.missing_keywords.map((kw) => (
                          <span
                            key={kw}
                            className="px-2.5 py-1 rounded-lg text-xs font-medium bg-rose-50 text-rose-700 border border-rose-200"
                          >
                            {kw}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  {result.matched_keywords.length > 0 && (
                    <div className="space-y-2">
                      <p className="text-xs font-semibold uppercase tracking-wider text-emerald-700">
                        {result.mode === "jd_match" ? "Matched Keywords" : "Detected Skills"} (
                        {result.matched_keywords.length})
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {result.matched_keywords.map((kw) => (
                          <span
                            key={kw}
                            className="px-2.5 py-1 rounded-lg text-xs font-medium bg-[#ECFDF5] text-emerald-700 border border-emerald-200"
                          >
                            {kw}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Prioritized Recommendations */}
              {result.recommendations.length > 0 && (
                <div className="bento-card rounded-2xl p-6 space-y-3">
                  <h2 className="font-display text-base font-semibold text-[#1E1B2E]">
                    Recommended Fixes
                  </h2>
                  <ul className="space-y-2.5">
                    {result.recommendations.map((rec, idx) => (
                      <li
                        key={idx}
                        className="flex items-start gap-2.5 rounded-xl bg-[#FAF7F2] border border-[#E5DEC9] p-3 text-xs"
                      >
                        <span
                          className={`px-2 py-0.5 rounded-md border text-[10px] font-semibold uppercase shrink-0 ${
                            PRIORITY_BADGE_COLORS[rec.priority] ?? PRIORITY_BADGE_COLORS.low
                          }`}
                        >
                          {rec.priority}
                        </span>
                        <div>
                          <span className="font-semibold text-[#1E1B2E]">{rec.category}: </span>
                          <span className="text-[#57536E]">{rec.message}</span>
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Parsed Preview */}
              <div className="bento-card rounded-2xl p-6 space-y-3">
                <h2 className="font-display text-base font-semibold text-[#1E1B2E]">
                  What an ATS Extracted
                </h2>
                <div className="grid sm:grid-cols-2 gap-3 text-xs">
                  <div className="rounded-xl bg-[#FAF7F2] border border-[#E5DEC9] p-3">
                    <span className="text-[#7E7994]">Name: </span>
                    <span className="font-medium text-[#1E1B2E]">
                      {result.parsed_summary.name || "Not detected"}
                    </span>
                  </div>
                  <div className="rounded-xl bg-[#FAF7F2] border border-[#E5DEC9] p-3">
                    <span className="text-[#7E7994]">Email: </span>
                    <span className="font-medium text-[#1E1B2E]">
                      {result.parsed_summary.email || "Not detected"}
                    </span>
                  </div>
                  <div className="rounded-xl bg-[#FAF7F2] border border-[#E5DEC9] p-3">
                    <span className="text-[#7E7994]">Phone: </span>
                    <span className="font-medium text-[#1E1B2E]">
                      {result.parsed_summary.phone || "Not detected"}
                    </span>
                  </div>
                  <div className="rounded-xl bg-[#FAF7F2] border border-[#E5DEC9] p-3">
                    <span className="text-[#7E7994]">Sections: </span>
                    <span className="font-medium text-[#1E1B2E]">
                      {result.parsed_summary.detected_sections.length > 0
                        ? result.parsed_summary.detected_sections.join(", ")
                        : "None detected"}
                    </span>
                  </div>
                </div>
              </div>

              {!hasToken && (
                <div className="rounded-2xl bg-[#EEF2FF] border border-[#4F46E5]/20 p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div>
                    <p className="font-display font-semibold text-sm text-[#1E1B2E]">
                      Want JobBuddy to auto-fill applications using your resume?
                    </p>
                    <p className="text-xs text-[#57536E] mt-0.5">
                      Save your profile once, discover matching roles, and review pre-filled forms.
                    </p>
                  </div>
                  <Link
                    href="/login"
                    className="bg-[#4F46E5] text-white px-4 py-2 rounded-xl text-xs font-semibold hover:bg-[#4338CA] shrink-0 text-center transition-colors"
                  >
                    Sign in free →
                  </Link>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
