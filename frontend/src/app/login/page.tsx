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
    <div className="min-h-[85vh] flex items-center justify-center px-4">
      <div className="bento-card rounded-3xl p-8 w-full max-w-md">
        <div className="mb-6">
          <JobBuddyLogo size="lg" subtitle="AI Job Application Copilot" />
        </div>

        {/* Segmented Mode Toggle */}
        <div className="grid grid-cols-2 gap-1 p-1 rounded-2xl bg-[#F2ECE1] mb-6">
          <button
            type="button"
            onClick={() => { setMode("login"); setError(""); }}
            className={`py-2 rounded-xl text-xs font-semibold transition-all ${
              mode === "login"
                ? "bg-[#FFFDF9] text-[#1E1B2E] shadow-sm"
                : "text-[#57536E] hover:text-[#1E1B2E]"
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => { setMode("register"); setError(""); }}
            className={`py-2 rounded-xl text-xs font-semibold transition-all ${
              mode === "register"
                ? "bg-[#FFFDF9] text-[#1E1B2E] shadow-sm"
                : "text-[#57536E] hover:text-[#1E1B2E]"
            }`}
          >
            Create Account
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-1.5">
                  Full Name
                </label>
                <input
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  required
                  autoFocus
                  className="w-full bg-[#FFFDF9] border border-[#D4CBB3] rounded-xl px-3.5 py-2.5 text-sm text-[#1E1B2E] focus:outline-none focus:border-[#4F46E5]"
                  placeholder="Parth Bajaj"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-1.5">
                    Target City
                  </label>
                  <input
                    type="text"
                    value={location}
                    onChange={(e) => setLocation(e.target.value)}
                    required
                    className="w-full bg-[#FFFDF9] border border-[#D4CBB3] rounded-xl px-3.5 py-2.5 text-sm text-[#1E1B2E] focus:outline-none focus:border-[#4F46E5]"
                    placeholder="Gurugram, India"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-1.5">
                    Target Role
                  </label>
                  <input
                    type="text"
                    value={targetRole}
                    onChange={(e) => setTargetRole(e.target.value)}
                    required
                    className="w-full bg-[#FFFDF9] border border-[#D4CBB3] rounded-xl px-3.5 py-2.5 text-sm text-[#1E1B2E] focus:outline-none focus:border-[#4F46E5]"
                    placeholder="Software Engineer"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-1.5">
                    Phone <span className="normal-case font-normal text-[#7E7994]">(optional)</span>
                  </label>
                  <input
                    type="tel"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    className="w-full bg-[#FFFDF9] border border-[#D4CBB3] rounded-xl px-3.5 py-2.5 text-sm text-[#1E1B2E] focus:outline-none focus:border-[#4F46E5]"
                    placeholder="+91 98765 43210"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-1.5">
                    LinkedIn URL <span className="normal-case font-normal text-[#7E7994]">(optional)</span>
                  </label>
                  <input
                    type="url"
                    value={linkedinUrl}
                    onChange={(e) => setLinkedinUrl(e.target.value)}
                    className="w-full bg-[#FFFDF9] border border-[#D4CBB3] rounded-xl px-3.5 py-2.5 text-sm text-[#1E1B2E] focus:outline-none focus:border-[#4F46E5]"
                    placeholder="https://linkedin.com/in/..."
                  />
                </div>
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-1.5">
              Email
            </label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              autoFocus={mode === "login"}
              className="w-full bg-[#FFFDF9] border border-[#D4CBB3] rounded-xl px-3.5 py-2.5 text-sm text-[#1E1B2E] focus:outline-none focus:border-[#4F46E5]"
              placeholder="you@example.com"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wider text-[#57536E] mb-1.5">
              Password
            </label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={8}
              className="w-full bg-[#FFFDF9] border border-[#D4CBB3] rounded-xl px-3.5 py-2.5 text-sm text-[#1E1B2E] focus:outline-none focus:border-[#4F46E5]"
              placeholder="••••••••"
            />
          </div>

          {error && (
            <p className="text-xs font-medium text-rose-700 bg-rose-50 border border-rose-200 rounded-xl px-3.5 py-2.5">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full bg-[#4F46E5] text-white rounded-xl py-2.5 text-sm font-semibold hover:bg-[#4338CA] disabled:opacity-50 shadow-sm transition-all"
          >
            {loading
              ? "Please wait..."
              : mode === "login"
              ? "Sign In to Workspace →"
              : "Create Account →"}
          </button>
        </form>

        <div className="mt-5 pt-4 border-t border-[#E6DFCE] flex items-center justify-center gap-4 text-[11px] text-[#7E7994]">
          <a href="/privacy" className="hover:text-[#1E1B2E] hover:underline">Privacy Policy</a>
          <span>·</span>
          <a href="/terms" className="hover:text-[#1E1B2E] hover:underline">Terms of Service</a>
        </div>
      </div>
    </div>
  );
}
