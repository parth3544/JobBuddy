"use client";
/**
 * App navigation.
 *
 * Desktop (md+): one plain top bar — logo, five destinations, the "Needs you"
 * count, and an Account menu.
 * Mobile: a slim top bar (logo + account) and a bottom tab bar. People check
 * JobBuddy on their phone in short sessions; the five destinations sit where
 * the thumb is, instead of behind a hamburger menu.
 *
 * Marigold always means "needs you" — the count of questions waiting.
 */
import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
import { api, preloadAppData } from "@/lib/api";
import { JobBuddyLogo } from "@/components/JobBuddyLogo";

type IconName = "home" | "jobs" | "resume" | "chat" | "applied";

const PRIMARY_LINKS: { href: string; label: string; short: string; icon: IconName }[] = [
  { href: "/dashboard", label: "Home", short: "Home", icon: "home" },
  { href: "/jobs", label: "Find jobs", short: "Jobs", icon: "jobs" },
  { href: "/profile", label: "My resume", short: "Resume", icon: "resume" },
  { href: "/chat", label: "Ask AI", short: "Ask AI", icon: "chat" },
  { href: "/history", label: "Applied", short: "Applied", icon: "applied" },
];

const ACCOUNT_LINKS = [
  { href: "/extension", label: "Browser helper", desc: "Fill forms on LinkedIn, Naukri and other login sites" },
  { href: "/settings", label: "Settings", desc: "Job search, autopilot and AI key" },
];

/** True when the signed-in app chrome (top bar + mobile tab bar) is shown. */
export function showsAppNav(pathname: string | null, isAuthenticated: boolean): boolean {
  if (!pathname) return false;
  if (pathname === "/login" || pathname === "/") return false;
  if (pathname === "/ats-checker" && !isAuthenticated) return false;
  return true;
}

function Icon({ name }: { name: IconName }) {
  const common = {
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className: "h-[22px] w-[22px]",
    "aria-hidden": true,
  };
  switch (name) {
    case "home":
      return (
        <svg {...common}>
          <path d="M3.5 10.5 12 4l8.5 6.5" />
          <path d="M6 9v10.5h12V9" />
          <path d="M10 19.5v-5h4v5" />
        </svg>
      );
    case "jobs":
      return (
        <svg {...common}>
          <rect x="3.5" y="7" width="17" height="12.5" rx="2" />
          <path d="M9 7V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5V7" />
          <path d="M3.5 12.5h17" />
        </svg>
      );
    case "resume":
      return (
        <svg {...common}>
          <path d="M6 3.5h8l4 4v13H6z" />
          <path d="M14 3.5v4h4" />
          <path d="M9 12h6M9 15.5h6" />
        </svg>
      );
    case "chat":
      return (
        <svg {...common}>
          <path d="M4 5.5h16v10H9l-5 4z" />
          <path d="M8.5 10.5h7" />
        </svg>
      );
    case "applied":
      return (
        <svg {...common}>
          <rect x="4" y="4" width="16" height="16" rx="2.5" />
          <path d="m8.5 12.5 2.5 2.5 4.5-5.5" />
        </svg>
      );
  }
}

function NeedsYouCount({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <span
      className="inline-flex min-w-[18px] h-[18px] items-center justify-center rounded-full px-1 text-[11px] font-bold leading-none bg-marigold text-ink"
      aria-label={`${count} need you`}
    >
      {count > 99 ? "99+" : count}
    </span>
  );
}

export function NavBar() {
  const pathname = usePathname();
  const router = useRouter();
  const { email, isAuthenticated, logout } = useAuth();
  const [accountOpen, setAccountOpen] = useState(false);
  const [needsAnswerCount, setNeedsAnswerCount] = useState(0);
  const accountRef = useRef<HTMLDivElement>(null);

  const visible = showsAppNav(pathname, isAuthenticated);

  useEffect(() => {
    if (!isAuthenticated || !visible) return;
    api.jobs.getBlockedFields()
      .then((res) => setNeedsAnswerCount(res.paused_job_count ?? 0))
      .catch(() => {});
  }, [isAuthenticated, pathname, visible]);

  useEffect(() => {
    if (!isAuthenticated) return;
    for (const { href } of [...PRIMARY_LINKS, ...ACCOUNT_LINKS]) {
      router.prefetch?.(href);
    }
    router.prefetch?.("/ats-checker");
    const timer = setTimeout(() => preloadAppData(), 600);
    return () => clearTimeout(timer);
  }, [isAuthenticated, router]);

  useEffect(() => {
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

  if (!visible) return null;

  const isAccountRoute = ACCOUNT_LINKS.some((l) => l.href === pathname);
  const isActive = (href: string) => pathname === href || pathname?.startsWith(`${href}/`);

  function handleLogout() {
    setAccountOpen(false);
    logout();
    router.push("/login");
  }

  const accountMenu = (
    <div
      role="menu"
      className="absolute right-0 top-full mt-2 w-[min(18rem,calc(100vw-2rem))] rounded-panel bg-surface border border-line shadow-lg p-1.5 z-50"
    >
      {isAuthenticated && email && (
        <div className="px-3 py-2 mb-1 border-b border-line">
          <p className="text-xs text-muted">Signed in as</p>
          <p className="text-sm font-medium text-ink truncate">{email}</p>
        </div>
      )}
      {ACCOUNT_LINKS.map(({ href, label, desc }) => (
        <Link
          key={href}
          href={href}
          role="menuitem"
          onClick={() => setAccountOpen(false)}
          className={`block px-3 py-2.5 rounded-control transition-colors ${
            isActive(href) ? "bg-fern-soft text-fern-hover" : "text-ink hover:bg-surface-2"
          }`}
        >
          <span className="block text-sm font-semibold">{label}</span>
          <span className="block text-xs text-muted mt-0.5">{desc}</span>
        </Link>
      ))}
      {isAuthenticated && (
        <div className="mt-1 pt-1 border-t border-line">
          <button
            type="button"
            role="menuitem"
            onClick={handleLogout}
            className="w-full text-left px-3 py-2.5 rounded-control text-sm font-semibold text-rose-700 hover:bg-rose-50 transition-colors"
          >
            Log out
          </button>
        </div>
      )}
    </div>
  );

  return (
    <>
      <header className="sticky top-0 z-40 bg-surface/95 backdrop-blur-sm border-b border-line">
        <nav
          aria-label="Main navigation"
          className="max-w-6xl mx-auto h-14 px-4 sm:px-6 flex items-center gap-6"
        >
          <Link href="/dashboard" className="flex items-center shrink-0" aria-label="JobBuddy home">
            <JobBuddyLogo size="sm" />
          </Link>

          {/* Desktop destinations */}
          <ul className="hidden md:flex items-stretch h-full gap-1">
            {PRIMARY_LINKS.map(({ href, label }) => {
              const active = isActive(href);
              return (
                <li key={href} className="flex">
                  <Link
                    href={href}
                    aria-current={active ? "page" : undefined}
                    className={`relative inline-flex items-center gap-1.5 px-3 text-sm font-medium transition-colors ${
                      active ? "text-ink" : "text-muted hover:text-ink"
                    }`}
                  >
                    {label}
                    {href === "/jobs" && <NeedsYouCount count={needsAnswerCount} />}
                    {active && (
                      <span className="absolute left-3 right-3 bottom-0 h-[3px] rounded-t bg-fern" aria-hidden="true" />
                    )}
                  </Link>
                </li>
              );
            })}
          </ul>

          <div className="ml-auto relative" ref={accountRef}>
            <button
              type="button"
              onClick={() => setAccountOpen((o) => !o)}
              aria-haspopup="menu"
              aria-expanded={accountOpen}
              aria-label="Account menu"
              className={`inline-flex items-center gap-2 h-9 pl-1 pr-2.5 rounded-full border transition-colors ${
                accountOpen || isAccountRoute
                  ? "border-line-2 bg-surface-2"
                  : "border-line hover:bg-surface-2"
              }`}
            >
              <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-fern-soft text-fern-hover text-xs font-bold uppercase">
                {(email ?? "?").slice(0, 1)}
              </span>
              <span className="hidden sm:inline text-sm font-medium text-ink">Account</span>
              <svg
                className={`w-3.5 h-3.5 text-muted transition-transform ${accountOpen ? "rotate-180" : ""}`}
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
            {accountOpen && accountMenu}
          </div>
        </nav>
      </header>

      {/* Mobile bottom tab bar */}
      <nav
        aria-label="Tab bar"
        className="md:hidden fixed inset-x-0 bottom-0 z-40 bg-surface border-t border-line pb-safe"
      >
        <ul className="grid grid-cols-5 h-[var(--tabbar-h)]">
          {PRIMARY_LINKS.map(({ href, short, icon }) => {
            const active = isActive(href);
            return (
              <li key={href} className="flex">
                <Link
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={`relative flex-1 flex flex-col items-center justify-center gap-1 text-[11px] font-medium transition-colors ${
                    active ? "text-fern" : "text-muted"
                  }`}
                >
                  {active && (
                    <span className="absolute top-0 inset-x-4 h-[3px] rounded-b bg-fern" aria-hidden="true" />
                  )}
                  <span className="relative">
                    <Icon name={icon} />
                    {href === "/jobs" && needsAnswerCount > 0 && (
                      <span className="absolute -top-1.5 -right-3">
                        <NeedsYouCount count={needsAnswerCount} />
                      </span>
                    )}
                  </span>
                  {short}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </>
  );
}
