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
      setError("Could not check match");
    } finally {
      setLoading(false);
    }
  }

  if (error) return <span className="text-xs text-red-500">{error}</span>;
  return (
    <button
      onClick={analyze}
      disabled={loading}
      className="text-xs text-blue-600 hover:text-blue-800 border border-blue-200 rounded px-2 py-0.5 disabled:opacity-50 whitespace-nowrap"
    >
      {loading ? "…" : "AI Match"}
    </button>
  );
}
