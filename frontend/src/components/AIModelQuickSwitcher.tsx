"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";

interface ModelOption {
  id: string;
  label: string;
  free_tier?: boolean;
}

const PROVIDER_LABELS: Record<string, string> = {
  gemini: "Gemini",
  openai: "OpenAI",
  anthropic: "Anthropic",
};

export function AIModelQuickSwitcher({ className = "" }: { className?: string }) {
  const [provider, setProvider] = useState("gemini");
  const [modelName, setModelName] = useState("gemini-2.5-flash");
  const [models, setModels] = useState<ModelOption[]>([]);
  const [source, setSource] = useState<string>("curated");
  const [hasKey, setHasKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");
  const [warning, setWarning] = useState<string>("");

  useEffect(() => {
    let active = true;
    async function load() {
      let activeProvider = "gemini";
      let activeModel = "gemini-2.5-flash";
      let keyConfigured = false;

      try {
        const llm = await api.settings.getLLM();
        activeProvider = llm.provider || "gemini";
        activeModel = llm.model_name || activeModel;
        keyConfigured = true;
        if (active) setWarning(llm.model_warning ?? "");
      } catch {
        keyConfigured = false;
      }

      if (!active) return;
      setProvider(activeProvider);
      setModelName(activeModel);
      setHasKey(keyConfigured);

      try {
        const res = await api.settings.getModels(activeProvider);
        if (!active) return;
        setModels(res.models);
        setSource(res.source);
      } catch {
        // Keep empty list if offline
      }
    }
    load();
    return () => {
      active = false;
    };
  }, []);

  async function handleModelChange(nextModel: string) {
    if (!hasKey || !nextModel || nextModel === modelName) return;
    setModelName(nextModel);
    setSaving(true);
    setStatusMsg("");
    setErrorMsg("");
    try {
      const updated = await api.settings.saveLLM(provider, "", nextModel);
      setModelName(updated.model_name);
      setWarning(updated.model_warning ?? "");
      setStatusMsg("Model updated.");
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Could not update model.");
    } finally {
      setSaving(false);
    }
  }

  const safeModels = Array.isArray(models) ? models : [];
  const options =
    safeModels.some((m) => m.id === modelName) || !modelName
      ? safeModels
      : [{ id: modelName, label: modelName }, ...safeModels];

  return (
    <div className={`rounded-control border border-line bg-canvas px-4 py-3 ${className}`}>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <label htmlFor="ai-model-quick-select" className="text-sm font-semibold text-ink">
              Active AI Model ({PROVIDER_LABELS[provider] ?? provider})
            </label>
            <span className="text-xs px-1.5 py-0.5 rounded-control bg-surface-2 text-ink-2">
              {source === "live" ? "your key's models" : "common models"}
            </span>
          </div>
          {!hasKey && (
            <p className="text-sm text-marigold-ink mt-0.5">
              No API key saved yet.{" "}
              <Link href="/settings" className="underline font-semibold">
                Add one in Settings
              </Link>{" "}
              to choose a model.
            </p>
          )}
          {warning && <p className="text-sm text-marigold-ink mt-0.5">{warning}</p>}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            id="ai-model-quick-select"
            aria-label="Active AI Model"
            value={modelName}
            disabled={!hasKey || saving || options.length === 0}
            onChange={(e) => handleModelChange(e.target.value)}
            className="h-10 max-w-full border border-line-2 bg-surface rounded-control px-2.5 text-sm text-ink disabled:bg-surface-2 disabled:text-muted"
          >
            {options.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
          {statusMsg && <span role="status" className="text-sm text-fern-hover font-semibold">{statusMsg}</span>}
          {errorMsg && <span role="alert" className="text-sm text-rose-700">{errorMsg}</span>}
        </div>
      </div>
    </div>
  );
}
