"use client";
import { useState } from "react";

const STORAGE_KEY_PREFIX = "ja_viewed_posts";

function getStorageKey(): string {
  if (typeof window === "undefined") return `${STORAGE_KEY_PREFIX}:anon`;
  const email = localStorage.getItem("user_email");
  return email ? `${STORAGE_KEY_PREFIX}:${email}` : `${STORAGE_KEY_PREFIX}:anon`;
}

export function useViewedJobs() {
  const [viewedIds, setViewedIds] = useState<Set<string>>(() => {
    try {
      return new Set(JSON.parse(localStorage.getItem(getStorageKey()) || "[]"));
    } catch {
      return new Set();
    }
  });

  function markViewed(id: string) {
    setViewedIds((prev) => {
      const next = new Set(prev);
      next.add(id);
      localStorage.setItem(getStorageKey(), JSON.stringify(Array.from(next)));
      return next;
    });
  }

  return { viewedIds, markViewed };
}
