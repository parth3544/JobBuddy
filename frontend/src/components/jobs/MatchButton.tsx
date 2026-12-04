"use client";
import React, { useState } from "react";
import { api } from "@/lib/api";

export function MatchButton({
  jobId,
  onResult,
}: {
  jobId: string;
  onResult: (r: { score: number; verdict: string; reason: string }) => void;
}) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function analyze(e: React.MouseEvent) {
    e.stopPropagation();
    setLoading(true);
    setError("");
    try {
      const r = await api.jobs.analyzeMatch(jobId);
      onResult(r);
    } catch {
      setError("Rating failed. Check your AI key in Settings.");
    } finally {
      setLoading(false);
    }
  }

  if (error) return <span className="text-xs text-rose-700">{error}</span>;
  return (
    <button
      onClick={analyze}
      disabled={loading}
      className="h-8 px-2.5 text-xs font-semibold text-fern-hover border border-fern/40 rounded-control hover:bg-fern-soft disabled:opacity-50 whitespace-nowrap"
    >
      {loading ? "Rating…" : "Rate match"}
    </button>
  );
}
