"use client";
import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { api, JobSearchConfig, QueuedJobItem, QueueStats, BlockedFieldsResponse } from "@/lib/api";
import { Toggle } from "@/components/Toggle";
import { StatusBadge, STATUS_COLORS } from "@/components/StatusBadge";
import { ViewedFilter } from "@/components/ViewedFilter";
import { TagInput, UrlListInput, Button, AlertMessage } from "@/components/ui";
import { formatDate, toUtcMs, detectLevel, LEVEL_LABELS, LEVEL_COLORS, SOURCE_LABELS, VERDICT_STYLE, VERDICT_LABEL } from "@/lib/utils";
import { filterAvailableJobs, sortAvailableJobs, primaryCity, wordMatchScore, toggleInList, SortMode, ViewedFilterMode } from "@/lib/jobFilters";
import { useViewedJobs } from "@/hooks/useViewedJobs";

export function NeedsAnswerPanel() {
  const [data, setData]           = useState<BlockedFieldsResponse | null>(null);
  const [loading, setLoading]     = useState(true);
  const [addingFor, setAddingFor] = useState<string | null>(null);
  const [answerInput, setAnswerInput] = useState("");
  const [pendingSaves, setPendingSaves] = useState(0);
  const [retrying, setRetrying]   = useState(false);
  const [unblockedIds, setUnblockedIds] = useState<string[]>([]);
  const [msg, setMsg]             = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    api.jobs.getBlockedFields()
      .then(setData)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  function handleAddAnswer(question: string) {
    const val = answerInput.trim();
    if (!val) return;

    const removedItem = data?.blocked_questions.find(
      (q) => q.question.trim().toLowerCase() === question.trim().toLowerCase()
    );

    // Optimistic UI update: clear editor & remove question immediately so user can answer the next one without waiting
    setAddingFor(null);
    setAnswerInput("");
    setData((prev) =>
      prev
        ? {
            ...prev,
            blocked_questions: prev.blocked_questions.filter(
              (q) => q.question.trim().toLowerCase() !== question.trim().toLowerCase()
            ),
          }
        : prev
    );
    setPendingSaves((n) => n + 1);

    void (async () => {
      try {
        await api.profile.addQA(question, val, "user");
        const res = await api.jobs.resolveBlockedField(question);
        if (res.unblocked_job_ids?.length) {
          setUnblockedIds((prev) => Array.from(new Set([...prev, ...(res.unblocked_job_ids ?? [])])));
        }
        setData((prev) =>
          prev
            ? {
                ...prev,
                paused_job_count: Math.max(0, prev.paused_job_count - (res.unblocked_jobs ?? 0)),
              }
            : prev
        );
        setMsg({
          type: "ok",
          text:
            res.unblocked_jobs > 0
              ? `Saved answer and unblocked ${res.unblocked_jobs} job(s).`
              : `Saved answer for "${question.slice(0, 40)}".`,
        });
      } catch (err) {
        if (removedItem) {
          setData((prev) =>
            prev
              ? { ...prev, blocked_questions: [removedItem, ...prev.blocked_questions] }
              : prev
          );
        }
        setMsg({ type: "err", text: err instanceof Error ? err.message : "Save failed." });
      } finally {
        setPendingSaves((n) => Math.max(0, n - 1));
      }
    })();
  }

  async function handleRetryUnblocked() {
    if (!unblockedIds.length) return;
    setRetrying(true);
    setMsg(null);
    try {
      const res = await api.jobs.autoApplyBulk(unblockedIds);
      setUnblockedIds([]);
      setMsg({ type: "ok", text: `Auto-apply started for ${res.dispatched} unblocked job(s)!` });
      const fresh = await api.jobs.getBlockedFields();
      setData(fresh);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Retry failed." });
    } finally {
      setRetrying(false);
    }
  }

  async function handleRetryPaused() {
    setRetrying(true);
    setMsg(null);
    try {
      const paused = await api.jobs.getQueue("paused", 50);
      const ids = Array.from(new Set([...unblockedIds, ...paused.map((j) => j.id)]));
      if (!ids.length) {
        setMsg({ type: "ok", text: "No paused or unblocked jobs to retry." });
        return;
      }
      const res = await api.jobs.autoApplyBulk(ids);
      setUnblockedIds([]);
      setMsg({ type: "ok", text: `Re-queued ${res.dispatched} job(s) in Autopilot.` });
      const fresh = await api.jobs.getBlockedFields();
      setData(fresh);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Retry failed." });
    } finally {
      setRetrying(false);
    }
  }

  if (loading) {
    return (
      <div className="space-y-3" aria-busy="true" aria-label="Loading questions">
        <div className="h-16 bg-orange-50/70 border border-orange-100 rounded-lg animate-pulse" />
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="border border-gray-200 rounded-lg p-4 bg-white animate-pulse space-y-2.5">
            <div className="flex items-center justify-between gap-3">
              <div className="h-4 bg-gray-200 rounded w-3/5" />
              <div className="h-7 bg-gray-200 rounded w-16" />
            </div>
            <div className="h-3 bg-gray-100 rounded w-24" />
          </div>
        ))}
      </div>
    );
  }

  if (!data || (data.paused_job_count === 0 && (data.blocked_questions?.length ?? 0) === 0) || (data.blocked_questions?.length ?? 0) === 0) {
    return (
      <div className="space-y-4">
        <AlertMessage msg={msg} />
        {pendingSaves > 0 ? (
          <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 text-sm text-blue-800">
            Saving {pendingSaves} answer(s) in background…
          </div>
        ) : unblockedIds.length > 0 ? (
          <div className="bg-emerald-50 border border-emerald-200 rounded-lg p-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-sm font-medium text-emerald-900">
                All questions answered — {unblockedIds.length} job(s) unblocked and ready!
              </p>
              <p className="text-xs text-emerald-700 mt-1">
                Your answers were saved to your Q&amp;A profile and embeddings. Click Retry Auto-Apply to submit now.
              </p>
            </div>
            <Button size="sm" onClick={handleRetryUnblocked} loading={retrying} loadingText="Starting Auto-Apply…">
              Retry Auto-Apply ({unblockedIds.length})
            </Button>
          </div>
        ) : (
          <div className="text-center py-10 text-gray-400">
            <p className="text-sm">No paused jobs — all fields are answerable.</p>
          </div>
        )}
      </div>
    );
  }

  return (
    <div>
      <div className="bg-orange-50 border border-orange-200 rounded-lg p-4 mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm font-medium text-orange-900">
            {data.paused_job_count} job(s) paused because these questions couldn&apos;t be auto-answered.
          </p>
          <p className="text-xs text-orange-700 mt-1">
            Answer them below → the questions are saved to your Q&amp;A profile → tap Retry to unblock and apply.
          </p>
        </div>
        <Button size="sm" onClick={handleRetryPaused} loading={retrying} loadingText="Retrying…">
          Retry Paused in Autopilot
        </Button>
      </div>

      <AlertMessage msg={msg} className="mb-4" />

      <div className="space-y-3">
        {data.blocked_questions.map((item) => {
          const { question, job_count, options = [], suggested_answer = "", required } = item;
          const isOpen = addingFor === question;
          return (
            <div key={question} className="border border-gray-200 rounded-lg p-4 bg-white">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <p className="text-sm font-medium text-gray-900">{question}</p>
                    {required && (
                      <span className="px-1.5 py-0.5 rounded bg-red-50 text-red-700 text-[10px] font-semibold">
                        Required
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-gray-400 mt-0.5">Blocks {job_count} job(s)</p>

                  {options.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {options.map((opt) => {
                        const selectedOpt = isOpen && answerInput.trim() === opt;
                        return (
                          <button
                            key={opt}
                            type="button"
                            onClick={() => {
                              setAddingFor(question);
                              setAnswerInput(opt);
                            }}
                            className={`px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
                              selectedOpt
                                ? "bg-blue-600 text-white border-blue-600"
                                : "bg-gray-50 text-gray-700 border-gray-200 hover:border-blue-400 hover:bg-blue-50"
                            }`}
                          >
                            {opt}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {suggested_answer && !isOpen && (
                    <div className="mt-2 flex items-center gap-2 flex-wrap">
                      <button
                        type="button"
                        onClick={() => {
                          setAddingFor(question);
                          setAnswerInput(suggested_answer);
                        }}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200 text-xs font-medium hover:bg-indigo-100 max-w-full"
                      >
                        <span className="truncate">Suggested: {suggested_answer}</span>
                      </button>
                    </div>
                  )}
                </div>

                <Button
                  size="sm"
                  onClick={() => {
                    setAddingFor(question);
                    setAnswerInput(suggested_answer || options[0] || "");
                  }}
                  className="flex-shrink-0"
                >
                  Answer
                </Button>
              </div>
              {isOpen && (
                <div className="mt-3 flex gap-2">
                  <input
                    type="text"
                    value={answerInput}
                    onChange={(e) => setAnswerInput(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && handleAddAnswer(question)}
                    placeholder="Your answer..."
                    autoFocus
                    className="flex-1 min-w-0 border border-gray-300 rounded px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                  <Button size="sm" onClick={() => handleAddAnswer(question)}>
                    Save
                  </Button>
                  <button onClick={() => setAddingFor(null)} className="text-xs text-gray-400 hover:text-gray-600">Cancel</button>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ─── Queue panel ───────────────────────────────────────────────────────────────

