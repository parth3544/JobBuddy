"use client";
/**
 * Settings → AI assistant.
 *
 * With a key saved, the panel shows the provider and a model dropdown that
 * saves on change and then checks the model with one tiny call ("Test key").
 * Adding a key and changing the provider are collapsed until asked for, so the
 * page does not open on an empty key form every time.
 */
import { useCallback, useEffect, useState } from "react";
import {
  api,
  AvailableModelOption,
  LLMSettingsResponse,
  LLMTestResult,
  LLMTestStatus,
} from "@/lib/api";
import { AlertMessage, Button, SectionCard } from "@/components/ui";

type Msg = { type: "ok" | "err"; text: string } | null;

export const PROVIDERS = [
  { value: "gemini", label: "Google Gemini", hint: "Free key at aistudio.google.com → Get API key", defaultModel: "gemini-2.5-flash", placeholder: "AIzaSy…" },
  { value: "openai", label: "OpenAI", hint: "Key from platform.openai.com", defaultModel: "gpt-4o", placeholder: "sk-…" },
  { value: "anthropic", label: "Anthropic (Claude)", hint: "Key from console.anthropic.com", defaultModel: "claude-sonnet-4-6", placeholder: "sk-ant-…" },
];

const providerLabel = (p: string) => PROVIDERS.find((x) => x.value === p)?.label ?? p;

const STATUS_STYLE: Record<LLMTestStatus, string> = {
  ok: "bg-fern-soft border-fern text-fern-hover",
  quota: "bg-marigold-soft border-marigold text-marigold-ink",
  model_unavailable: "bg-marigold-soft border-marigold text-marigold-ink",
  invalid_key: "bg-rose-50 border-rose-500 text-rose-800",
  error: "bg-rose-50 border-rose-500 text-rose-800",
};

const KEY_STATUS_LABEL: Record<LLMTestStatus, string> = {
  ok: "Works",
  quota: "Quota used",
  model_unavailable: "Model not on plan",
  invalid_key: "Not valid",
  error: "Error",
};

const INPUT =
  "w-full h-11 border border-line-2 rounded-control px-3 text-sm bg-surface";

function SecretInput({ id, value, onChange, placeholder }: {
  id: string;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <input
        id={id}
        type={show ? "text" : "password"}
        autoComplete="off"
        spellCheck={false}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className={`${INPUT} pr-16 font-mono`}
      />
      <button
        type="button"
        onClick={() => setShow(!show)}
        className="absolute right-1 top-1/2 -translate-y-1/2 h-9 px-2 text-sm text-muted hover:text-ink"
      >
        {show ? "Hide" : "Show"}
      </button>
    </div>
  );
}

function withCurrent(models: AvailableModelOption[], current: string): AvailableModelOption[] {
  if (!current || models.some((m) => m.id === current)) return models;
  return [{ id: current, label: `${current} (current)` }, ...models];
}

export function LLMSettingsPanel() {
  const [current, setCurrent] = useState<LLMSettingsResponse | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [models, setModels] = useState<AvailableModelOption[]>([]);
  const [modelSource, setModelSource] = useState("curated");
  const [loadingModels, setLoadingModels] = useState(false);
  const [savingModel, setSavingModel] = useState(false);
  const [testing, setTesting] = useState(false);
  const [test, setTest] = useState<LLMTestResult | null>(null);
  const [msg, setMsg] = useState<Msg>(null);

  // Collapsed forms
  const [addOpen, setAddOpen] = useState(false);
  const [newKey, setNewKey] = useState("");
  const [addingKey, setAddingKey] = useState(false);
  const [removingIdx, setRemovingIdx] = useState<number | null>(null);
  const [setupOpen, setSetupOpen] = useState(false);
  const [setupProvider, setSetupProvider] = useState("gemini");
  const [setupKeys, setSetupKeys] = useState("");
  const [setupModels, setSetupModels] = useState<AvailableModelOption[]>([]);
  const [setupModel, setSetupModel] = useState("gemini-2.5-flash");
  const [savingSetup, setSavingSetup] = useState(false);

  const loadModels = useCallback(async (provider: string) => {
    setLoadingModels(true);
    try {
      const res = await api.settings.getModels(provider);
      setModelSource(res.source);
      return res.models;
    } catch {
      return [] as AvailableModelOption[];
    } finally {
      setLoadingModels(false);
    }
  }, []);

  useEffect(() => {
    api.settings.getLLM()
      .then(async (s) => {
        setCurrent(s);
        setModels(await loadModels(s.provider));
      })
      .catch(() => setCurrent(null))
      .finally(() => setLoaded(true));
  }, [loadModels]);

  async function runTest(modelName?: string) {
    setTesting(true);
    setTest(null);
    try {
      const res = await api.settings.testLLM(modelName);
      setTest(res);
      if (res.switched_to) {
        setCurrent((c) => (c ? { ...c, model_name: res.switched_to!, model_warning: null } : c));
      }
    } catch (err) {
      setTest({
        status: "error",
        message: err instanceof Error ? err.message : "The test did not run.",
        model_name: modelName ?? current?.model_name ?? "",
        key_results: [],
      });
    } finally {
      setTesting(false);
    }
  }

  async function changeModel(next: string) {
    if (!current || !next || next === current.model_name) return;
    setSavingModel(true);
    setMsg(null);
    try {
      const updated = await api.settings.saveLLM(current.provider, undefined, next);
      setCurrent(updated);
      setMsg({ type: "ok", text: `Model changed to ${updated.model_name}. Checking that your key can use it…` });
      await runTest(updated.model_name);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Could not change the model." });
    } finally {
      setSavingModel(false);
    }
  }

  async function addKey(e: React.FormEvent) {
    e.preventDefault();
    if (!newKey.trim()) return;
    setAddingKey(true);
    setMsg(null);
    try {
      const updated = await api.settings.addLLMKey(newKey.trim());
      setCurrent(updated);
      setNewKey("");
      setAddOpen(false);
      setMsg({ type: "ok", text: `Key added. You have ${updated.api_key_hints?.length ?? 1} keys; JobBuddy switches to the next one when a key hits its limit.` });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Could not add the key." });
    } finally {
      setAddingKey(false);
    }
  }

  async function removeKey(idx: number) {
    setRemovingIdx(idx);
    setMsg(null);
    try {
      const updated = await api.settings.deleteLLMKey(idx);
      setCurrent(updated);
      setTest(null);
      setMsg({ type: "ok", text: "Key removed." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Could not remove the key." });
    } finally {
      setRemovingIdx(null);
    }
  }

  async function openSetup(provider: string) {
    setSetupOpen(true);
    setSetupProvider(provider);
    setSetupModel(PROVIDERS.find((p) => p.value === provider)?.defaultModel ?? "");
    setSetupModels(await loadModels(provider));
  }

  async function saveSetup(e: React.FormEvent) {
    e.preventDefault();
    const keys = setupKeys.split(/[\n,]+/).map((k) => k.trim()).filter(Boolean);
    if (keys.length === 0) {
      setMsg({ type: "err", text: "Paste at least one API key." });
      return;
    }
    setSavingSetup(true);
    setMsg(null);
    try {
      const saved = await api.settings.saveLLM(
        setupProvider,
        keys.length === 1 ? keys[0] : undefined,
        setupModel || undefined,
        keys.length > 1 ? keys : undefined,
      );
      setCurrent(saved);
      setSetupKeys("");
      setSetupOpen(false);
      setModels(await loadModels(saved.provider));
      setMsg({ type: "ok", text: `Saved ${keys.length === 1 ? "your key" : `${keys.length} keys`}. Checking it now…` });
      await runTest(saved.model_name);
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Could not save the key." });
    } finally {
      setSavingSetup(false);
    }
  }

  const hints = current
    ? (current.api_key_hints?.length ? current.api_key_hints : [current.api_key_hint])
    : [];
  const keyStatus = new Map((test?.key_results ?? []).map((r) => [r.key_hint, r.status]));
  const setupInfo = PROVIDERS.find((p) => p.value === setupProvider) ?? PROVIDERS[0];

  const setupForm = setupOpen && (
    <form onSubmit={saveSetup} aria-label="Set up AI provider" className="mt-4 p-4 rounded-control border border-line bg-canvas space-y-4">
      <div>
        <label htmlFor="llm-setup-provider" className="block text-sm font-semibold text-ink mb-1.5">Provider</label>
        <select
          id="llm-setup-provider"
          value={setupProvider}
          onChange={(e) => openSetup(e.target.value)}
          className={INPUT}
        >
          {PROVIDERS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
        </select>
        <p className="text-sm text-muted mt-1.5">{setupInfo.hint}</p>
      </div>
      <div>
        <label htmlFor="llm-setup-model" className="block text-sm font-semibold text-ink mb-1.5">Model</label>
        <select
          id="llm-setup-model"
          value={setupModel}
          onChange={(e) => setSetupModel(e.target.value)}
          className={INPUT}
        >
          {withCurrent(setupModels, setupModel).map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
        </select>
      </div>
      <div>
        <label htmlFor="llm-setup-keys" className="block text-sm font-semibold text-ink mb-1.5">
          API key{setupProvider === "gemini" ? "s" : ""}
        </label>
        <textarea
          id="llm-setup-keys"
          rows={setupProvider === "gemini" ? 3 : 1}
          autoComplete="off"
          spellCheck={false}
          value={setupKeys}
          onChange={(e) => setSetupKeys(e.target.value)}
          placeholder={setupProvider === "gemini" ? `${setupInfo.placeholder} (one per line for backups)` : setupInfo.placeholder}
          className="w-full border border-line-2 rounded-control px-3 py-2.5 text-sm font-mono bg-surface"
        />
        {current && (
          <p className="text-sm text-muted mt-1.5">Saving replaces your current keys.</p>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={savingSetup} loadingText="Saving…">Save and test</Button>
        <Button type="button" variant="ghost" onClick={() => setSetupOpen(false)}>Cancel</Button>
      </div>
    </form>
  );

  return (
    <SectionCard
      title="AI assistant"
      description="JobBuddy uses this to answer form questions, rate matches and tailor your resume. Keys are encrypted and never shown again after you save them."
    >
      {!loaded && <p className="text-sm text-muted">Loading…</p>}

      {loaded && !current && (
        <div>
          <p className="text-sm text-ink-2 max-w-[60ch]">
            Add a key to turn on AI answers. A free Google Gemini key from AI Studio is enough.
          </p>
          {!setupOpen && (
            <Button type="button" className="mt-3" onClick={() => openSetup("gemini")}>Add a key</Button>
          )}
          {setupForm}
        </div>
      )}

      {loaded && current && (
        <div className="space-y-5">
          {/* Provider + model */}
          <div className="rounded-control border border-line p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm text-ink-2">
                Provider: <span className="font-semibold text-ink">{providerLabel(current.provider)}</span>
              </p>
              {!setupOpen && (
                <Button type="button" variant="ghost" size="sm" onClick={() => openSetup(current.provider)}>
                  Change provider
                </Button>
              )}
            </div>

            <div className="mt-3">
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <label htmlFor="llm-model-select" className="text-sm font-semibold text-ink">Model</label>
                <button
                  type="button"
                  onClick={async () => setModels(await loadModels(current.provider))}
                  disabled={loadingModels}
                  className="h-9 text-sm font-medium text-fern hover:text-fern-hover disabled:opacity-50"
                >
                  {loadingModels ? "Loading…" : modelSource === "live" ? "Refresh list" : "Load my key's models"}
                </button>
              </div>
              <select
                id="llm-model-select"
                value={current.model_name}
                disabled={savingModel}
                onChange={(e) => changeModel(e.target.value)}
                className={INPUT}
              >
                {withCurrent(models, current.model_name).map((m) => (
                  <option key={m.id} value={m.id}>{m.label}</option>
                ))}
              </select>
              {current.model_warning && (
                <p className="mt-2 text-sm text-marigold-ink bg-marigold-soft border-l-4 border-marigold rounded-control px-3 py-2">
                  {current.model_warning}
                </p>
              )}
            </div>

            <div className="mt-4 flex flex-wrap items-center gap-3">
              <Button type="button" variant="secondary" onClick={() => runTest()} loading={testing} loadingText="Testing…">
                Test key
              </Button>
              <span className="text-sm text-muted">One tiny request with each saved key.</span>
            </div>
            {test && (
              <p role="status" className={`mt-3 text-sm px-3.5 py-2.5 rounded-control border-l-4 ${STATUS_STYLE[test.status]}`}>
                {test.message}
              </p>
            )}
          </div>

          {/* Keys */}
          <div>
            <p className="text-sm font-semibold text-ink mb-2">Saved keys</p>
            <ul className="space-y-2">
              {hints.map((h, i) => {
                const st = keyStatus.get(h);
                return (
                  <li key={`${h}-${i}`} className="flex items-center gap-3 px-3 min-h-[44px] rounded-control border border-line bg-canvas">
                    <span className="text-sm text-muted w-16 shrink-0">{i === 0 ? "Main" : `Backup ${i}`}</span>
                    <span className="text-sm font-mono text-ink flex-1 truncate">{h}</span>
                    {st && (
                      <span className={`text-xs font-semibold px-2 py-0.5 rounded-control ${
                        st === "ok" ? "bg-fern-soft text-fern-hover"
                          : st === "invalid_key" || st === "error" ? "bg-rose-50 text-rose-700"
                            : "bg-marigold-soft text-marigold-ink"
                      }`}>
                        {KEY_STATUS_LABEL[st]}
                      </span>
                    )}
                    {hints.length > 1 && (
                      <button
                        type="button"
                        onClick={() => removeKey(i)}
                        disabled={removingIdx === i}
                        className="h-9 px-2 text-sm font-medium text-rose-700 hover:text-rose-800 disabled:opacity-50"
                      >
                        {removingIdx === i ? "Removing…" : "Remove"}
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>

            {!addOpen ? (
              <Button type="button" variant="secondary" className="mt-3" onClick={() => setAddOpen(true)} aria-expanded={false}>
                Add a key
              </Button>
            ) : (
              <form onSubmit={addKey} aria-label="Add a backup key" className="mt-3 p-4 rounded-control border border-line bg-canvas space-y-3">
                <label htmlFor="llm-new-key" className="block text-sm font-semibold text-ink">
                  Backup {providerLabel(current.provider)} key
                </label>
                <SecretInput
                  id="llm-new-key"
                  value={newKey}
                  onChange={setNewKey}
                  placeholder={PROVIDERS.find((p) => p.value === current.provider)?.placeholder}
                />
                <p className="text-sm text-muted">When one key hits its limit, JobBuddy uses the next one.</p>
                <div className="flex flex-wrap gap-2">
                  <Button type="submit" loading={addingKey} loadingText="Saving…" disabled={!newKey.trim()}>Save key</Button>
                  <Button type="button" variant="ghost" onClick={() => { setAddOpen(false); setNewKey(""); }}>Cancel</Button>
                </div>
              </form>
            )}
          </div>

          {setupForm}

          {!current.embedding_capable && (
            <p className="text-sm text-marigold-ink bg-marigold-soft border-l-4 border-marigold rounded-control px-3 py-2">
              Resume search does not work with Anthropic. Use Gemini or OpenAI to turn it on.
            </p>
          )}
        </div>
      )}

      <AlertMessage msg={msg} className="mt-4" />
    </SectionCard>
  );
}
