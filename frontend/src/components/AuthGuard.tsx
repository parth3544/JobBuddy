"use client";
import { useEffect, useState } from "react";
import { useRouter, usePathname } from "next/navigation";

const PUBLIC_PATHS = ["/login", "/", "/ats-checker", "/privacy", "/terms"];

export function AuthGuard({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const token = localStorage.getItem("auth_token");
    const isPublic = PUBLIC_PATHS.includes(pathname);

    if (!token && !isPublic) {
      // Not logged in on a protected page → go to login
      router.replace("/login");
    } else if (token && pathname === "/login") {
      // Already logged in, hit /login → go to dashboard
      router.replace("/dashboard");
    } else {
      setReady(true);
    }
  }, [pathname, router]);

  // Suppress flash: hold render until redirect decision is made
  if (!ready) return null;
  return <>{children}</>;
}
