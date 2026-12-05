"use client";
/**
 * Public landing page — explains the problem and what each module does,
 * over a Three.js animated hero (see Hero3D).
 */
import Link from "next/link";
import dynamic from "next/dynamic";

// three.js is ~146 kB. Load it after the page has painted, in the browser only;
// the copy and the buttons do not wait for it.
const Hero3D = dynamic(() => import("@/components/Hero3D").then((m) => m.Hero3D), {
  ssr: false,
  loading: () => null,
});
import { JobBuddyLogo } from "@/components/JobBuddyLogo";

const PROBLEMS = [
  {
    title: "Jobs are scattered everywhere",
    body: "LinkedIn, Naukri, Internshala, Google Jobs, company career pages, even hiring posts and Google Forms — checking them all daily is a job in itself.",
  },
  {
    title: "Every application asks the same questions",
    body: "Name, notice period, expected CTC, \"why do you want to work here\" — typed out hundreds of times into hundreds of slightly different forms.",
  },
  {
    title: "The good postings close before you see them",
    body: "Entry-level roles get flooded within hours. By the time you find a posting manually, it's already closed or buried.",
  },
];

const MODULES = [
  {
    name: "Unified Discovery",
    body: "JobBuddy searches 7+ job boards and your tracked career pages, removes duplicates, filters by your preferences, and queues only matching roles.",
  },
  {
    name: "Smart Autopilot",
    body: "On public job forms (Greenhouse, Lever, Ashby, Google Forms), JobBuddy applies for you when the match is strong and every answer comes from your profile or answers you approved. Anything else waits for you.",
  },
  {
    name: "Browser Helper",
    body: "For LinkedIn, Naukri and other sites where you sign in, the Chrome extension fills the form in your own browser. You check the answers and click Submit.",
  },
  {
    name: "Answer Memory",
    body: "Every question you answer once is remembered and reused automatically on future applications.",
  },
  {
    name: "Career Guide",
    body: "Your profile, application history, and saved answers help recommend better roles and track what gets you interviews.",
  },
];

export default function WelcomePage() {
  return (
    <div className="relative -mx-4 sm:-mx-6 -my-5 sm:-my-8 overflow-x-hidden">
      {/* ── Top Bar ── */}
      <header className="relative z-20 max-w-5xl mx-auto px-4 sm:px-6 pt-5 sm:pt-6 flex items-center justify-between gap-2">
        <JobBuddyLogo size="md" />
        <div className="flex items-center gap-1.5 sm:gap-3 shrink-0">
          <Link
            href="/ats-checker"
            className="hidden sm:inline-flex text-sm font-medium text-fern hover:text-fern-hover px-3 py-1.5 rounded-control transition-colors whitespace-nowrap"
          >
            ATS Checker
          </Link>
          <Link
            href="/login"
            className="text-xs sm:text-sm font-medium text-ink-2 hover:text-ink px-2.5 sm:px-3 py-1.5 rounded-control transition-colors whitespace-nowrap"
          >
            Sign in
          </Link>
          <Link
            href="/login"
            className="bg-fern text-white px-3 sm:px-4 py-2 rounded-control text-xs sm:text-sm font-semibold hover:bg-fern-hover shadow-sm transition-all whitespace-nowrap"
          >
            Get started
          </Link>
        </div>
      </header>

      {/* ── Hero ── */}
      <section className="relative min-h-[82vh] flex flex-col items-center justify-center text-center px-6 py-16">
        <Hero3D />
        <div className="relative z-10 inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-surface border border-line shadow-sm mb-6">
          <span className="h-2 w-2 rounded-full bg-fern animate-pulse" />
          <span className="text-xs font-semibold tracking-wide text-ink-2">
            Copilot, not autopilot
          </span>
        </div>
        <h1 className="relative z-10 font-display text-5xl md:text-6xl font-bold glow-text leading-[1.08] max-w-3xl">
          Your entire job search.
          <br />
          One calm system.
        </h1>
        <p className="relative z-10 mt-6 max-w-xl text-ink-2 text-base sm:text-lg leading-relaxed">
          JobBuddy sweeps every platform, drafts tailored answers from your resume,
          and pre-fills applications — while you keep full control of the final click.
        </p>
        <div className="relative z-10 mt-8 flex flex-wrap justify-center gap-3">
          <Link
            href="/login"
            className="bg-fern text-white px-7 py-3 rounded-control text-sm font-semibold hover:bg-fern-hover shadow-sm transition-all"
          >
            Start applying smarter →
          </Link>
          <Link
            href="/ats-checker"
            className="bg-surface border border-fern/30 px-7 py-3 rounded-control text-sm font-semibold text-fern hover:bg-fern-soft transition-colors"
          >
            Free ATS Score Checker
          </Link>
          <a
            href="#how"
            className="bg-surface border border-line-2 px-7 py-3 rounded-control text-sm font-semibold text-ink hover:bg-surface-2 transition-colors"
          >
            See how it works
          </a>
        </div>
      </section>

      {/* ── The problem ── */}
      <section className="max-w-5xl mx-auto px-6 py-16">
        <div className="text-center mb-10">
          <span className="inline-block text-xs font-semibold text-fern mb-2">
            Why it&apos;s broken
          </span>
          <h2 className="font-display text-3xl font-bold text-ink mb-2">
            Applying shouldn&apos;t feel like a second job
          </h2>
          <p className="text-ink-2 text-sm sm:text-base max-w-lg mx-auto">
            Most of the grind is copy-pasting the same details across dozens of tabs.
          </p>
        </div>
        <div className="grid md:grid-cols-3 gap-5">
          {PROBLEMS.map((p, idx) => (
            <div key={p.title} className="bento-card rounded-panel p-6 transition-transform hover:-translate-y-0.5">
              <span className="inline-flex items-center justify-center h-7 w-7 rounded-lg bg-surface-2 text-xs font-mono font-semibold text-ink-2 mb-4">
                0{idx + 1}
              </span>
              <h3 className="font-display font-semibold text-ink mb-2">{p.title}</h3>
              <p className="text-sm text-ink-2 leading-relaxed">{p.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ── The modules ── */}
      <section id="how" className="max-w-5xl mx-auto px-6 pb-24 pt-6">
        <div className="text-center mb-10">
          <span className="inline-block text-xs font-semibold text-fern mb-2">
            The Copilot Stack
          </span>
          <h2 className="font-display text-3xl font-bold text-ink mb-2">
            Five modules, one pipeline
          </h2>
          <p className="text-ink-2 text-sm sm:text-base max-w-lg mx-auto">
            From automated discovery to reviewed submission — built to keep you in the driver&apos;s seat.
          </p>
        </div>
        <div className="grid md:grid-cols-2 gap-5">
          {MODULES.map((m, idx) => (
            <div
              key={m.name}
              className="bento-card rounded-panel p-6 hover:border-fern/40 transition-all"
            >
              <span className="inline-flex items-center justify-center h-7 w-7 rounded-lg bg-fern-soft text-xs font-mono font-semibold text-fern mb-4">
                0{idx + 1}
              </span>
              <h3 className="font-display font-semibold text-ink text-lg mb-2">{m.name}</h3>
              <p className="text-sm text-ink-2 leading-relaxed">{m.body}</p>
            </div>
          ))}
        </div>
        <div className="text-center mt-12">
          <Link
            href="/login"
            className="inline-flex items-center gap-2 bg-fern text-white px-8 py-3.5 rounded-control text-sm font-semibold hover:bg-fern-hover shadow-sm transition-all"
          >
            Sign in &amp; launch workspace →
          </Link>
        </div>
      </section>

      <footer className="relative z-10 max-w-5xl mx-auto px-6 pb-10 pt-6 border-t border-line flex flex-wrap items-center justify-between gap-4 text-xs text-muted">
        <span>© {new Date().getFullYear()} JobBuddy · AI Job Copilot</span>
        <div className="flex items-center gap-4">
          <Link href="/privacy" className="hover:text-ink hover:underline">Privacy Policy</Link>
          <Link href="/terms" className="hover:text-ink hover:underline">Terms of Service</Link>
        </div>
      </footer>
    </div>
  );
}
