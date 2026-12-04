import Link from "next/link";
import { JobBuddyLogo } from "@/components/JobBuddyLogo";

export default function PrivacyPage() {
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
        <h1 className="font-display text-2xl font-bold text-[#1E1B2E]">Privacy Policy</h1>
        <p className="text-xs text-[#7E7994]">Last updated: November 2026</p>

        <section className="space-y-2">
          <h2 className="font-display text-base font-semibold text-[#1E1B2E]">1. Data We Collect</h2>
          <p>
            JobBuddy stores your account email, hashed password, resume/profile information, saved Q&amp;A
            answers, job search preferences, and application history. Third-party API keys and platform
            tokens you provide (such as LLM keys, SerpAPI keys, or LinkedIn cookies) are encrypted at rest
            before storage.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="font-display text-base font-semibold text-[#1E1B2E]">2. How Data Is Isolated &amp; Used</h2>
          <p>
            Your profile, vector knowledge base, and encrypted credentials are strictly scoped to your
            account ID and are used solely to discover jobs, generate form answers via your configured
            AI provider, and pre-fill application forms in your browser. We do not sell your data or
            share credentials across accounts.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="font-display text-base font-semibold text-[#1E1B2E]">3. Chrome Extension Permissions</h2>
          <p>
            The JobBuddy Chrome extension only reads and fills form fields on job application pages you
            visit or queue, communicating with your authenticated JobBuddy backend using your Bearer token.
          </p>
        </section>

        <section className="space-y-2">
          <h2 className="font-display text-base font-semibold text-[#1E1B2E]">4. Data Deletion</h2>
          <p>
            You can delete your uploaded resume knowledge base, Q&amp;A pairs, and saved API keys at any
            time from the Profile and Settings pages.
          </p>
        </section>
      </article>
    </div>
  );
}
