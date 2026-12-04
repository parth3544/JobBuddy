"use client";
/**
 * Public landing page — explains the problem and what each module does,
 * over a Three.js animated hero (see Hero3D).
 */
import Link from "next/link";
import { Hero3D } from "@/components/Hero3D";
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
    name: "AI Copilot Extension",
    body: "The Chrome extension opens queued jobs one at a time and fills the form using your profile and saved answers. You review and hit Submit — it never applies without you.",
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
    <div className="relative -mx-5 sm:-mx-6 -my-8 overflow-hidden">
      {/* ── Top Bar ── */}
      <header className="relative z-20 max-w-5xl mx-auto px-6 pt-6 flex items-center justify-between">
        <JobBuddyLogo size="md" />
        <div className="flex items-center gap-3">
          <Link
            href="/ats-checker"
            className="text-sm font-medium text-[#4F46E5] hover:text-[#4338CA] px-3 py-1.5 rounded-xl transition-colors"
          >
            ATS Checker
          </Link>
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

      {/* ── Hero ── */}
      <section className="relative min-h-[82vh] flex flex-col items-center justify-center text-center px-6 py-16">
        <Hero3D />
        <div className="relative z-10 inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-[#FFFDF9] border border-[#E5DEC9] shadow-sm mb-6">
          <span className="h-2 w-2 rounded-full bg-[#10B981] animate-pulse" />
          <span className="text-xs font-semibold tracking-wide text-[#57536E]">
            Copilot, not autopilot
          </span>
        </div>
        <h1 className="relative z-10 font-display text-5xl md:text-6xl font-bold glow-text leading-[1.08] max-w-3xl">
          Your entire job search.
          <br />
          One calm system.
        </h1>
        <p className="relative z-10 mt-6 max-w-xl text-[#57536E] text-base sm:text-lg leading-relaxed">
          JobBuddy sweeps every platform, drafts tailored answers from your resume,
          and pre-fills applications — while you keep full control of the final click.
        </p>
        <div className="relative z-10 mt-8 flex flex-wrap justify-center gap-3">
          <Link
            href="/login"
            className="bg-[#4F46E5] text-white px-7 py-3 rounded-xl text-sm font-semibold hover:bg-[#4338CA] shadow-sm transition-all"
          >
            Start applying smarter →
          </Link>
          <Link
            href="/ats-checker"
            className="bg-[#FFFDF9] border border-[#4F46E5]/30 px-7 py-3 rounded-xl text-sm font-semibold text-[#4F46E5] hover:bg-[#EEF2FF] transition-colors"
          >
            Free ATS Score Checker
          </Link>
          <a
            href="#how"
            className="bg-[#FFFDF9] border border-[#D4CBB3] px-7 py-3 rounded-xl text-sm font-semibold text-[#1E1B2E] hover:bg-[#F2ECE1] transition-colors"
          >
            See how it works
          </a>
        </div>
      </section>

      {/* ── The problem ── */}
      <section className="max-w-5xl mx-auto px-6 py-16">
        <div className="text-center mb-10">
          <span className="inline-block text-xs font-semibold uppercase tracking-widest text-[#4F46E5] mb-2">
            Why it&apos;s broken
          </span>
          <h2 className="font-display text-3xl font-bold text-[#1E1B2E] mb-2">
            Applying shouldn&apos;t feel like a second job
          </h2>
          <p className="text-[#57536E] text-sm sm:text-base max-w-lg mx-auto">
            Most of the grind is copy-pasting the same details across dozens of tabs.
          </p>
        </div>
        <div className="grid md:grid-cols-3 gap-5">
          {PROBLEMS.map((p, idx) => (
            <div key={p.title} className="bento-card rounded-2xl p-6 transition-transform hover:-translate-y-0.5">
              <span className="inline-flex items-center justify-center h-7 w-7 rounded-lg bg-[#F2ECE1] text-xs font-mono font-semibold text-[#57536E] mb-4">
                0{idx + 1}
              </span>
              <h3 className="font-display font-semibold text-[#1E1B2E] mb-2">{p.title}</h3>
              <p className="text-sm text-[#57536E] leading-relaxed">{p.body}</p>
            </div>
          ))}
        </div>
      </section>

      {/* ── The modules ── */}
      <section id="how" className="max-w-5xl mx-auto px-6 pb-24 pt-6">
        <div className="text-center mb-10">
          <span className="inline-block text-xs font-semibold uppercase tracking-widest text-[#10B981] mb-2">
            The Copilot Stack
          </span>
          <h2 className="font-display text-3xl font-bold text-[#1E1B2E] mb-2">
            Four modules, one pipeline
          </h2>
          <p className="text-[#57536E] text-sm sm:text-base max-w-lg mx-auto">
            From automated discovery to reviewed submission — built to keep you in the driver&apos;s seat.
          </p>
        </div>
        <div className="grid md:grid-cols-2 gap-5">
          {MODULES.map((m, idx) => (
            <div
              key={m.name}
              className="bento-card rounded-2xl p-6 hover:border-[#4F46E5]/40 transition-all"
            >
              <span className="inline-flex items-center justify-center h-7 w-7 rounded-lg bg-[#EEF2FF] text-xs font-mono font-semibold text-[#4F46E5] mb-4">
                0{idx + 1}
              </span>
              <h3 className="font-display font-semibold text-[#1E1B2E] text-lg mb-2">{m.name}</h3>
              <p className="text-sm text-[#57536E] leading-relaxed">{m.body}</p>
            </div>
          ))}
        </div>
        <div className="text-center mt-12">
          <Link
            href="/login"
            className="inline-flex items-center gap-2 bg-[#4F46E5] text-white px-8 py-3.5 rounded-xl text-sm font-semibold hover:bg-[#4338CA] shadow-sm transition-all"
          >
            Sign in &amp; launch workspace →
          </Link>
        </div>
      </section>

      <footer className="relative z-10 max-w-5xl mx-auto px-6 pb-10 pt-6 border-t border-[#E6DFCE] flex flex-wrap items-center justify-between gap-4 text-xs text-[#7E7994]">
        <span>© {new Date().getFullYear()} JobBuddy · AI Job Copilot</span>
        <div className="flex items-center gap-4">
          <Link href="/privacy" className="hover:text-[#1E1B2E] hover:underline">Privacy Policy</Link>
          <Link href="/terms" className="hover:text-[#1E1B2E] hover:underline">Terms of Service</Link>
        </div>
      </footer>
    </div>
  );
}
