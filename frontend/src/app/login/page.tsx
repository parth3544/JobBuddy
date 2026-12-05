"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";
import { JobBuddyLogo } from "@/components/JobBuddyLogo";

export default function LoginPage() {
  const router = useRouter();
  const { login } = useAuth();
  const [mode, setMode]             = useState<"login" | "register">("login");
  const [email, setEmail]           = useState("");
  const [password, setPassword]     = useState("");
  const [fullName, setFullName]     = useState("");
  const [location, setLocation]     = useState("");
  const [targetRole, setTargetRole] = useState("");
  const [phone, setPhone]           = useState("");
  const [linkedinUrl, setLinkedinUrl] = useState("");
  const [error, setError]           = useState("");
  const [loading, setLoading]       = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const { access_token } = mode === "login"
        ? await api.auth.login(email, password)
        : await api.auth.register(email, password, {
            full_name: fullName.trim() || undefined,
            location: location.trim() || undefined,
            target_role: targetRole.trim() || undefined,
            phone: phone.trim() || undefined,
            linkedin_url: linkedinUrl.trim() || undefined,
          });
      login(access_token, email);
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-[85vh] flex items-center justify-center px-1 sm:px-4">
      <div className="bento-card rounded-3xl p-5 sm:p-8 w-full max-w-md">
        <div className="mb-6">
          <JobBuddyLogo size="lg" subtitle="AI Job Application Copilot" />
        </div>

        {/* Segmented Mode Toggle */}
        <div className="grid grid-cols-2 gap-1 p-1 rounded-panel bg-surface-2 mb-6">
          <button
            type="button"
            onClick={() => { setMode("login"); setError(""); }}
            className={`py-2 rounded-control text-xs font-semibold transition-all ${
              mode === "login"
                ? "bg-surface text-ink shadow-sm"
                : "text-ink-2 hover:text-ink"
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => { setMode("register"); setError(""); }}
            className={`py-2 rounded-control text-xs font-semibold transition-all ${
              mode === "register"
                ? "bg-surface text-ink shadow-sm"
                : "text-ink-2 hover:text-ink"
            }`}
          >
            Create Account
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-ink-2 mb-1.5">
                  Full Name
                </label>
                <input
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  required
                  autoFocus
                  className="w-full bg-surface border border-line-2 rounded-control px-3.5 py-2.5 text-sm text-ink focus:outline-none focus:border-fern"
                  placeholder="Parth Bajaj"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-ink-2 mb-1.5">
                    Target City
                  </label>
                  <input
                    type="text"
                    value={location}
                    onChange={(e) => setLocation(e.target.value)}
                    required
                    className="w-full bg-surface border border-line-2 rounded-control px-3.5 py-2.5 text-sm text-ink focus:outline-none focus:border-fern"
                    placeholder="Gurugram, India"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-ink-2 mb-1.5">
                    Target Role
                  </label>
                  <input
                    type="text"
                    value={targetRole}
                    onChange={(e) => setTargetRole(e.target.value)}
                    required
                    className="w-full bg-surface border border-line-2 rounded-control px-3.5 py-2.5 text-sm text-ink focus:outline-none focus:border-fern"
                    placeholder="Software Engineer"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-ink-2 mb-1.5">
                    Phone <span className="normal-case font-normal text-muted">(optional)</span>
                  </label>
                  <input
                    type="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    className="w-full bg-surface border border-line-2 rounded-control px-3.5 py-2.5 text-sm text-ink focus:outline-none focus:border-fern"
                    placeholder="+91 98765 43210"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-ink-2 mb-1.5">
                    LinkedIn URL <span className="normal-case font-normal text-muted">(optional)</span>
                  </label>
                  <input
                    type="url"
                    value={linkedinUrl}
                    onChange={(e) => setLinkedinUrl(e.target.value)}
                    className="w-full bg-surface border border-line-2 rounded-control px-3.5 py-2.5 text-sm text-ink focus:outline-none focus:border-fern"
                    placeholder="https://linkedin.com/in/..."
                  />
                </div>
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-ink-2 mb-1.5">
              Email
            </label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              autoFocus={mode === "login"}
              className="w-full bg-surface border border-line-2 rounded-control px-3.5 py-2.5 text-sm text-ink focus:outline-none focus:border-fern"
              placeholder="you@example.com"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-ink-2 mb-1.5">
              Password
            </label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={8}
              className="w-full bg-surface border border-line-2 rounded-control px-3.5 py-2.5 text-sm text-ink focus:outline-none focus:border-fern"
              placeholder="••••••••"
            />
          </div>

          {error && (
            <p className="text-xs font-medium text-rose-700 bg-rose-50 border border-rose-200 rounded-control px-3.5 py-2.5">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full bg-fern text-white rounded-control py-2.5 text-sm font-semibold hover:bg-fern-hover disabled:opacity-50 shadow-sm transition-all"
          >
            {loading
              ? "Please wait..."
              : mode === "login"
              ? "Sign In to Workspace →"
              : "Create Account →"}
          </button>
        </form>

        <div className="mt-5 pt-4 border-t border-line flex items-center justify-center gap-4 text-[11px] text-muted">
          <a href="/privacy" className="hover:text-ink hover:underline">Privacy Policy</a>
          <span>·</span>
          <a href="/terms" className="hover:text-ink hover:underline">Terms of Service</a>
        </div>
      </div>
    </div>
  );
}
