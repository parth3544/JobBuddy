import Link from "next/link";
import { JobBuddyLogo } from "@/components/JobBuddyLogo";

export default function TermsPage() {
  return (
    <div className="max-w-3xl mx-auto py-8 space-y-6">
      <div className="flex items-center justify-between">
        <Link href="/">
          <JobBuddyLogo size="md" />
        </Link>
        <Link href="/login" className="text-xs font-semibold text-[#4F46E5] hover:underline">
          Back to Sign In →
        </Link>
      </div>

      <article className="bento-card rounded-3xl p-8 space-y-5 text-sm text-[#57536E] leading-relaxed">
        <h1 className="font-display text-2xl font-bold text-[#1E1B2E]">Terms of Service</h1>
        <p className="text-xs text-[#7E7994]">Last updated: November 2026</p>

        <section className="space-y-2">
          <h2 className="font-display text-base font-semibold text-[#1E1B2E]">1. Copilot Responsibility</h2>
          <p>
            JobBuddy is an AI-assisted copilot. You are responsible for reviewing all generated form
            answers, solving verification challenges, and confirming final job application submissions.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="font-display text-base font-semibold text-[#1E1B2E]">2. Account &amp; Third-Party Credentials</h2>
          <p>
            Keep your account credentials secure and do not share a single browser profile across
            different JobBuddy accounts when using third-party job boards. You are responsible for
            complying with the terms of any third-party job platforms or AI providers you connect.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="font-display text-base font-semibold text-[#1E1B2E]">3. Service Availability</h2>
          <p>
            JobBuddy is provided &ldquo;as is&rdquo; without warranties of uninterrupted availability or
            guaranteed job placement outcomes.
          </p>
        </section>
      </article>
    </div>
  );
}
