"use client";
import { usePathname } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
import { showsAppNav } from "@/components/NavBar";

/**
 * Page container. When the app nav is shown, mobile pages get extra bottom
 * padding so the fixed tab bar never covers the last row of content.
 */
export function AppMain({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { isAuthenticated } = useAuth();
  const withTabBar = showsAppNav(pathname, isAuthenticated);

  return (
    <main
      className={`max-w-6xl mx-auto px-4 py-5 sm:px-6 sm:py-8 overflow-x-hidden ${
        withTabBar ? "pb-[calc(var(--tabbar-h)+env(safe-area-inset-bottom)+2rem)] md:pb-12" : ""
      }`}
    >
      {children}
    </main>
  );
}
