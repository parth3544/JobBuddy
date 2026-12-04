"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";

interface ModelOption {
  id: string;
  label: string;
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
      setStatusMsg("Model updated.");
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Could not update model.");
    } finally {
      setSaving(false);
    }
  }

  const options =
    models.some((m) => m.id === modelName) || !modelName
      ? models
      : [{ id: modelName, label: modelName }, ...models];

  return (
    <div className={`bg-gray-50 border border-gray-200 rounded-lg px-4 py-3 ${className}`}>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <label htmlFor="ai-model-quick-select" className="text-xs font-semibold text-gray-700">
              Active AI Model ({PROVIDER_LABELS[provider] ?? provider})
            </label>
            <span className="text-[11px] px-1.5 py-0.5 rounded bg-gray-200 text-gray-700">
              {source === "live" ? "live models" : "available models"}
            </span>
          </div>
          {!hasKey && (
            <p className="text-xs text-amber-700 mt-0.5">
              No personal API key saved yet —{" "}
              <Link href="/settings" className="underline font-medium">
                Configure API key in Settings
              </Link>{" "}
              to switch models.
            </p>
          )}
        </div>

        <div className="flex items-center gap-2">
          <select
            id="ai-model-quick-select"
            aria-label="Active AI Model"
            value={modelName}
            disabled={!hasKey || saving || options.length === 0}
            onChange={(e) => handleModelChange(e.target.value)}
            className="border border-gray-300 bg-white rounded px-2.5 py-1.5 text-xs text-gray-800 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:bg-gray-100 disabled:text-gray-500"
          >
            {options.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
          {statusMsg && <span className="text-xs text-green-700 font-medium">{statusMsg}</span>}
          {errorMsg && <span className="text-xs text-red-600">{errorMsg}</span>}
        </div>
      </div>
    </div>
  );
}
