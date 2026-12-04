"use client";
import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
import { api } from "@/lib/api";
import { JobBuddyLogo } from "@/components/JobBuddyLogo";

const PRIMARY_LINKS = [
  { href: "/dashboard", label: "Home" },
  { href: "/jobs", label: "Find Jobs" },
  { href: "/profile", label: "My Resume" },
  { href: "/chat", label: "Ask AI" },
  { href: "/history", label: "Applied" },
];

const ACCOUNT_LINKS = [
  { href: "/extension", label: "Browser Helper", desc: "Auto-fill forms on job sites" },
  { href: "/settings", label: "Settings", desc: "AI provider & account preferences" },
];

export function NavBar() {
  const pathname = usePathname();
  const router = useRouter();
  const { email, isAuthenticated, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [needsAnswerCount, setNeedsAnswerCount] = useState(0);
  const accountRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isAuthenticated || pathname === "/login" || pathname === "/") return;
    api.jobs.getBlockedFields()
      .then((res) => setNeedsAnswerCount(res.paused_job_count ?? 0))
      .catch(() => {});
  }, [isAuthenticated, pathname]);

  useEffect(() => {
    setMenuOpen(false);
    setAccountOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!accountOpen) return;
    function handleClickOutside(e: MouseEvent) {
      if (accountRef.current && !accountRef.current.contains(e.target as Node)) {
        setAccountOpen(false);
      }
    }
    function handleEscape(e: KeyboardEvent) {
      if (e.key === "Escape") setAccountOpen(false);
    }
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [accountOpen]);

  // Don't show workspace nav on login, landing page, or unauthenticated public ATS checker
  if (pathname === "/login" || pathname === "/" || (pathname === "/ats-checker" && !isAuthenticated)) {
    return null;
  }

  const isAccountRoute = ACCOUNT_LINKS.some((l) => l.href === pathname);

  function handleLogout() {
    setMenuOpen(false);
    setAccountOpen(false);
    logout();
    router.push("/login");
  }

  return (
    <header className="sticky top-0 z-50 px-3 sm:px-4 pt-3 pb-1">
      <nav
        aria-label="Main navigation"
        className="glass max-w-5xl mx-auto rounded-2xl px-4 py-2.5 flex items-center justify-between gap-4 shadow-sm"
      >
        <Link
          href="/dashboard"
          onClick={() => setMenuOpen(false)}
          className="flex items-center shrink-0"
        >
          <JobBuddyLogo size="sm" />
        </Link>

        {/* Primary desktop links — 5 plain-English destinations */}
        <div className="hidden md:flex items-center gap-1">
          {PRIMARY_LINKS.map(({ href, label }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-[13px] font-medium whitespace-nowrap transition-all ${
                  active
                    ? "bg-[#4F46E5] text-white shadow-sm"
                    : "text-[#57536E] hover:text-[#1E1B2E] hover:bg-[#F2ECE1]"
                }`}
              >
                <span>{label}</span>
                {href === "/jobs" && needsAnswerCount > 0 && (
                  <span
                    className={`px-1.5 py-0.2 rounded-full text-[10px] font-bold ${
                      active ? "bg-white/20 text-white" : "bg-amber-100 text-amber-800"
                    }`}
                  >
                    {needsAnswerCount}
                  </span>
                )}
              </Link>
            );
          })}
        </div>

        {/* Right side: Account menu (desktop) + Hamburger (mobile) */}
        <div className="flex items-center gap-2 shrink-0">
          <div className="hidden md:block relative" ref={accountRef}>
            <button
              type="button"
              onClick={() => setAccountOpen((o) => !o)}
              aria-haspopup="menu"
              aria-expanded={accountOpen}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-[13px] font-medium transition-all ${
                accountOpen || isAccountRoute
                  ? "bg-[#F2ECE1] text-[#1E1B2E]"
                  : "text-[#57536E] hover:text-[#1E1B2E] hover:bg-[#F2ECE1]"
              }`}
            >
              <span>Account</span>
              <svg
                className={`w-3.5 h-3.5 transition-transform ${accountOpen ? "rotate-180" : ""}`}
                viewBox="0 0 20 20"
                fill="currentColor"
                aria-hidden="true"
              >
                <path
                  fillRule="evenodd"
                  d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z"
                  clipRule="evenodd"
                />
              </svg>
            </button>

            {accountOpen && (
              <div
                role="menu"
                className="absolute right-0 mt-2 w-60 rounded-2xl bg-[#FFFDF9] border border-[#E5DEC9] shadow-lg p-1.5 z-50"
              >
                {isAuthenticated && email && (
                  <div className="px-3 py-2 mb-1 border-b border-[#EDE7DA]">
                    <p className="text-[11px] uppercase tracking-wider text-[#7E7994] font-semibold">
                      Signed in as
                    </p>
                    <p className="text-xs font-medium text-[#1E1B2E] truncate mt-0.5">{email}</p>
                  </div>
                )}

                {ACCOUNT_LINKS.map(({ href, label, desc }) => {
                  const active = pathname === href;
                  return (
                    <Link
                      key={href}
                      href={href}
                      role="menuitem"
                      onClick={() => setAccountOpen(false)}
                      className={`block px-3 py-2 rounded-xl transition-colors ${
                        active
                          ? "bg-[#EEF2FF] text-[#4F46E5]"
                          : "text-[#1E1B2E] hover:bg-[#F2ECE1]"
                      }`}
                    >
                      <span className="block text-xs font-semibold">{label}</span>
                      <span className="block text-[11px] text-[#7E7994] mt-0.5">{desc}</span>
                    </Link>
                  );
                })}

                {isAuthenticated && (
                  <div className="mt-1 pt-1 border-t border-[#EDE7DA]">
                    <button
                      type="button"
                      role="menuitem"
                      onClick={handleLogout}
                      className="w-full text-left px-3 py-2 rounded-xl text-xs font-semibold text-rose-600 hover:bg-rose-50 transition-colors"
                    >
                      Log out
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={() => setMenuOpen((o) => !o)}
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={menuOpen}
            className="md:hidden inline-flex h-10 w-10 items-center justify-center rounded-xl text-[#1E1B2E] hover:bg-[#F2ECE1] transition-colors"
          >
            {menuOpen ? (
              <span className="text-lg leading-none font-bold">✕</span>
            ) : (
              <span className="flex flex-col gap-1.5 w-4">
                <span className="h-0.5 w-full bg-[#1E1B2E] rounded-full" />
                <span className="h-0.5 w-full bg-[#1E1B2E] rounded-full" />
                <span className="h-0.5 w-full bg-[#1E1B2E] rounded-full" />
              </span>
            )}
          </button>
        </div>
      </nav>

      {/* Mobile drawer */}
      {menuOpen && (
        <div className="md:hidden glass max-w-5xl mx-auto mt-2 rounded-2xl p-3 shadow-md space-y-1">
          {PRIMARY_LINKS.map(({ href, label }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                onClick={() => setMenuOpen(false)}
                className={`block px-4 py-2.5 rounded-xl text-sm font-medium transition-all ${
                  active
                    ? "bg-[#4F46E5] text-white"
                    : "text-[#36324A] hover:bg-[#F2ECE1]"
                }`}
              >
                {label}
              </Link>
            );
          })}

          <div className="pt-2 mt-2 border-t border-[#E5DEC9] space-y-1">
            {ACCOUNT_LINKS.map(({ href, label }) => {
              const active = pathname === href;
              return (
                <Link
                  key={href}
                  href={href}
                  onClick={() => setMenuOpen(false)}
                  className={`block px-4 py-2.5 rounded-xl text-sm font-medium transition-all ${
                    active
                      ? "bg-[#EEF2FF] text-[#4F46E5]"
                      : "text-[#57536E] hover:bg-[#F2ECE1]"
                  }`}
                >
                  {label}
                </Link>
              );
            })}
          </div>

          {isAuthenticated && (
            <div className="pt-2 mt-2 border-t border-[#E5DEC9] flex items-center justify-between px-2">
              <span className="text-xs text-[#7E7994] truncate max-w-[200px]">{email}</span>
              <button
                type="button"
                onClick={handleLogout}
                className="px-3 py-2 rounded-xl text-xs font-semibold text-rose-600 hover:bg-rose-50 transition-colors"
              >
                Log out
              </button>
            </div>
          )}
        </div>
      )}
    </header>
  );
}
