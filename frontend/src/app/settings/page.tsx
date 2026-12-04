"use client";
import { useState, useEffect, useCallback } from "react";
import { api, LLMSettingsResponse, AvailableModelOption } from "@/lib/api";
import { Button, SectionCard, FormField, AlertMessage } from "@/components/ui";
import { SearchConfigForm } from "@/components/jobs/SearchConfigForm";

const PROVIDERS = [
  { value: "gemini",    label: "Google Gemini (free tier via AI Studio)", defaultModel: "gemini-2.5-flash" },
  { value: "openai",    label: "OpenAI (GPT-4o)",                         defaultModel: "gpt-4o" },
  { value: "anthropic", label: "Anthropic (Claude)",                      defaultModel: "claude-sonnet-4-6" },
];

// ─── Shared saved-key row ─────────────────────────────────────────────────────

function SavedKeyRow({ label, hint, onRemove, removing, integration }: {
  label: string;
  hint: string;
  onRemove: () => void;
  removing: boolean;
  integration?: "serpapi" | "linkedin" | "wellfound" | "acciojobs" | "telegram";
}) {
  const [testing, setTesting] = useState(false);
  const [status, setStatus] = useState<{ ok: boolean; detail: string } | null>(null);

  async function handleTest() {
    if (!integration) return;
    setTesting(true);
    setStatus(null);
    try {
      const res = await api.settings.verify(integration);
      setStatus({ ok: res.ok, detail: res.detail });
    } catch (err) {
      setStatus({ ok: false, detail: err instanceof Error ? err.message : "Test failed." });
    } finally {
      setTesting(false);
    }
  }

  return (
    <div className="p-3 bg-gray-50 rounded-lg border border-gray-200 mb-4 space-y-2">
      <div className="flex items-center gap-3">
        <div className="flex-1 min-w-0">
          <p className="text-xs text-gray-500 mb-0.5">{label}</p>
          <p className="text-sm font-mono text-gray-700 truncate">{hint}</p>
        </div>
        {integration && (
          <Button variant="ghost" size="sm" onClick={handleTest} loading={testing} loadingText="Testing…" className="text-indigo-600 hover:text-indigo-700 flex-shrink-0">
            Test
          </Button>
        )}
        <Button variant="ghost" size="sm" onClick={onRemove} loading={removing} loadingText="Removing..." className="text-red-600 hover:text-red-700 flex-shrink-0">
          Remove
        </Button>
      </div>
      {status && (
        <p className={`text-xs px-2.5 py-1 rounded ${status.ok ? "bg-green-50 text-green-700" : "bg-amber-50 text-amber-800"}`}>
          {status.ok ? "✓ " : "⚠ "}
          {status.detail}
        </p>
      )}
    </div>
  );
}

// ─── Show/hide password wrapper ───────────────────────────────────────────────

function PasswordInput({ value, onChange, placeholder, className = "" }: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  className?: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="relative">
      <input
        type={show ? "text" : "password"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className={`w-full border border-gray-300 rounded-lg px-3 py-2 pr-16 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 ${className}`}
      />
      <button
        type="button"
        onClick={() => setShow(!show)}
        className="absolute right-2 top-1/2 -translate-y-1/2 text-xs text-gray-400 hover:text-gray-600"
      >
        {show ? "Hide" : "Show"}
      </button>
    </div>
  );
}

// ─── LLM section ──────────────────────────────────────────────────────────────

function LLMSection() {
  const [current, setCurrent]         = useState<LLMSettingsResponse | null>(null);
  const [provider, setProvider]       = useState("gemini");
  const [apiKey, setApiKey]           = useState("");
  const [extraKey, setExtraKey]       = useState("");
  const [model, setModel]             = useState("gemini-2.5-flash");
  const [customModel, setCustomModel] = useState("");
  const [models, setModels]           = useState<AvailableModelOption[]>([]);
  const [modelSource, setModelSource] = useState<string>("curated");
  const [loadingModels, setLoadingModels] = useState(false);
  const [saving, setSaving]           = useState(false);
  const [addingKey, setAddingKey]     = useState(false);
  const [removingIdx, setRemovingIdx] = useState<number | null>(null);
  const [msg, setMsg]                 = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const loadModels = useCallback(async (p: string) => {
    setLoadingModels(true);
    try {
      const res = await api.settings.getModels(p);
      setModels(res.models);
      setModelSource(res.source);
    } catch {
      setModels([]);
    } finally {
      setLoadingModels(false);
    }
  }, []);

  useEffect(() => {
    api.settings.getLLM().then((s) => {
      setCurrent(s);
      setProvider(s.provider);
      setModel(s.model_name);
      loadModels(s.provider);
    }).catch(() => {
      loadModels("gemini");
    });
  }, [loadModels]);

  function onProviderChange(p: string) {
    setProvider(p);
    const def = PROVIDERS.find((x) => x.value === p)?.defaultModel ?? "";
    setModel(def);
    setCustomModel("");
    loadModels(p);
  }

  const effectiveModel = model === "__custom__" ? customModel.trim() : model.trim();
  const hasSavedForProvider = Boolean(current && current.provider === provider);
  const savedHints = hasSavedForProvider
    ? (current?.api_key_hints && current.api_key_hints.length > 0
        ? current.api_key_hints
        : current?.api_key_hint ? [current.api_key_hint] : [])
    : [];

  // If the saved/current model isn't in the dropdown options, include it so <select> stays in sync
  const dropdownModels = models.some((m) => m.id === model) || model === "__custom__" || !model
    ? models
    : [{ id: model, label: `${model} (current)` }, ...models];

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    const parsedKeys = apiKey
      .split(/[\n,]+/)
      .map((k) => k.trim())
      .filter(Boolean);

    if (parsedKeys.length === 0 && !hasSavedForProvider) {
      setMsg({ type: "err", text: "At least one API key is required." });
      return;
    }
    setSaving(true); setMsg(null);
    try {
      const saved = await api.settings.saveLLM(
        provider,
        parsedKeys.length === 1 ? parsedKeys[0] : undefined,
        effectiveModel || undefined,
        parsedKeys.length > 1 ? parsedKeys : undefined,
      );
      setCurrent(saved);
      setApiKey("");
      setMsg({
        type: "ok",
        text: parsedKeys.length > 0
          ? `Settings saved (${saved.api_key_hints?.length ?? 1} key(s) encrypted at rest).`
          : `Model updated to ${saved.model_name}.`,
      });
      if (provider === "gemini") loadModels("gemini");
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Save failed." });
    } finally {
      setSaving(false);
    }
  }

  async function handleAddKey(e: React.FormEvent) {
    e.preventDefault();
    if (!extraKey.trim()) return;
    setAddingKey(true); setMsg(null);
    try {
      const updated = await api.settings.addLLMKey(extraKey.trim());
      setCurrent(updated);
      setExtraKey("");
      setMsg({ type: "ok", text: `Backup API key added (${updated.api_key_hints?.length ?? 1} total).` });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to add key." });
    } finally {
      setAddingKey(false);
    }
  }

  async function handleRemoveKey(idx: number) {
    setRemovingIdx(idx); setMsg(null);
    try {
      const updated = await api.settings.deleteLLMKey(idx);
      setCurrent(updated);
      setMsg({ type: "ok", text: "API key removed." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to remove key." });
    } finally {
      setRemovingIdx(null);
    }
  }

  return (
    <SectionCard
      title={current ? "Update LLM Provider" : "Configure LLM Provider"}
      description="Used by the AI agent to fill application forms, answer questions, and match jobs. Keys are encrypted at rest and never returned after saving."
    >
      {current && (
        <div className="bg-green-50 border border-green-200 rounded-lg p-4 mb-5 text-sm text-green-700 space-y-1">
          <p className="font-medium text-green-800">Currently configured</p>
          <p>Provider: <strong>{current.provider}</strong> &middot; Model: <strong>{current.model_name}</strong></p>
          <p>Active keys: <strong>{current.api_key_hints?.length || 1}</strong> (switches automatically if one hits a limit)</p>
          {!current.embedding_capable && (
            <p className="text-yellow-700 mt-1">
              Note: Resume search is not available with Anthropic. Switch to Gemini or OpenAI to enable it.
            </p>
          )}
        </div>
      )}

      {savedHints.length > 0 && (
        <div className="mb-5 space-y-2">
          <p className="text-sm font-medium text-gray-700">Saved API Keys</p>
          <div className="space-y-2">
            {savedHints.map((h, i) => (
              <div key={`${h}-${i}`} className="flex items-center gap-3 p-2.5 bg-gray-50 rounded-lg border border-gray-200">
                <span className="text-xs font-medium text-gray-500 w-20 flex-shrink-0">
                  {i === 0 ? "Key #1 (Primary)" : `Key #${i + 1}`}
                </span>
                <span className="text-sm font-mono text-gray-700 flex-1 truncate">{h}</span>
                {savedHints.length > 1 && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => handleRemoveKey(i)}
                    loading={removingIdx === i}
                    loadingText="Removing..."
                    className="text-red-600 hover:text-red-700 flex-shrink-0"
                  >
                    Remove
                  </Button>
                )}
              </div>
            ))}
          </div>

          <form onSubmit={handleAddKey} className="flex gap-2 pt-1">
            <div className="flex-1">
              <PasswordInput
                value={extraKey}
                onChange={setExtraKey}
                placeholder={provider === "gemini" ? "Add a backup Gemini key (AIzaSy...)" : "Add another backup API key"}
              />
            </div>
            <Button type="submit" variant="secondary" loading={addingKey} loadingText="Adding...">
              + Add Key
            </Button>
          </form>
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">Provider</label>
          <select value={provider} onChange={(e) => onProviderChange(e.target.value)}
            className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500">
            {PROVIDERS.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </select>
        </div>

        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="block text-sm font-medium text-gray-700">Model</label>
            <button
              type="button"
              onClick={() => loadModels(provider)}
              disabled={loadingModels}
              className="text-xs text-blue-600 hover:underline disabled:opacity-50"
            >
              {loadingModels ? "Loading..." : `Refresh models (${modelSource})`}
            </button>
          </div>
          <select
            value={model}
            onChange={(e) => setModel(e.target.value)}
            className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          >
            {dropdownModels.map((m) => (
              <option key={m.id} value={m.id}>{m.label}</option>
            ))}
            <option value="__custom__">Custom model ID...</option>
          </select>
          {model === "__custom__" && (
            <input
              type="text"
              value={customModel}
              onChange={(e) => setCustomModel(e.target.value)}
              placeholder="Enter custom model name (e.g. gemini-2.5-flash-preview-05-20)"
              className="mt-2 w-full border border-gray-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          )}
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 mb-1">
            {hasSavedForProvider ? "Replace All Keys (optional — leave blank to keep existing keys)" : "API Key(s)"}
          </label>
          {provider === "gemini" && !hasSavedForProvider ? (
            <textarea
              rows={3}
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder={"AIzaSy... (paste one key, or multiple keys one per line)"}
              className="w-full border border-gray-300 rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          ) : (
            <PasswordInput
              value={apiKey}
              onChange={setApiKey}
              placeholder={provider === "gemini" ? "AIzaSy... (leave blank to only update model)" : provider === "openai" ? "sk-..." : "sk-ant-..."}
            />
          )}
          {provider === "gemini" && (
            <p className="text-xs text-gray-400 mt-1">
              Get free keys at <span className="font-medium text-gray-600">aistudio.google.com &rarr; Get API Key</span>. Adding multiple keys lets the agent rotate automatically if one hits its quota.
            </p>
          )}
        </div>

        <AlertMessage msg={msg} />
        <Button type="submit" loading={saving} loadingText="Saving...">
          {hasSavedForProvider ? "Update LLM Settings" : "Save LLM Key(s)"}
        </Button>
      </form>
    </SectionCard>
  );
}

// ─── SerpAPI section ──────────────────────────────────────────────────────────

function SerpApiSection() {
  const [key, setKey]           = useState("");
  const [hint, setHint]         = useState("");
  const [saving, setSaving]     = useState(false);
  const [removing, setRemoving] = useState(false);
  const [msg, setMsg]           = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    api.settings.getSerpApi().then((r) => { if (r.configured) setHint(r.api_key_hint); }).catch(() => {});
  }, []);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!key.trim()) { setMsg({ type: "err", text: "API key is required." }); return; }
    setSaving(true); setMsg(null);
    try {
      await api.settings.saveSerpApi(key.trim());
      setHint("****..." + key.trim().slice(-4));
      setKey("");
      setMsg({ type: "ok", text: "SerpAPI key saved." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Save failed." });
    } finally { setSaving(false); }
  }

  async function handleRemove() {
    setRemoving(true); setMsg(null);
    try {
      await api.settings.deleteSerpApi();
      setHint("");
      setMsg({ type: "ok", text: "SerpAPI key removed." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Remove failed." });
    } finally { setRemoving(false); }
  }

  return (
    <SectionCard
      title="Google Jobs — SerpAPI Key"
      description="Required for reliable Google Jobs scraping. Without a key the backend falls back to Playwright, which may hit rate limits. Get a free key (100 searches/mo) at serpapi.com."
    >
      {hint ? (
        <SavedKeyRow label="Saved key" hint={hint} onRemove={handleRemove} removing={removing} integration="serpapi" />
      ) : (
        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">API Key</label>
            <PasswordInput value={key} onChange={setKey} placeholder="your-serpapi-key" />
          </div>
          <Button type="submit" loading={saving} loadingText="Saving...">Save SerpAPI Key</Button>
        </form>
      )}
      <AlertMessage msg={msg} />
    </SectionCard>
  );
}

// ─── LinkedIn session cookie ──────────────────────────────────────────────────

function LinkedInSection() {
  const [liAt, setLiAt]         = useState("");
  const [hint, setHint]         = useState("");
  const [saving, setSaving]     = useState(false);
  const [removing, setRemoving] = useState(false);
  const [msg, setMsg]           = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    api.settings.getLinkedInCookie().then((r) => { if (r.configured) setHint(r.hint); }).catch(() => {});
  }, []);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!liAt.trim()) { setMsg({ type: "err", text: "Cookie value is required." }); return; }
    setSaving(true); setMsg(null);
    try {
      const r = await api.settings.saveLinkedInCookie(liAt.trim());
      setHint(r.hint); setLiAt("");
      setMsg({ type: "ok", text: "LinkedIn session cookie saved." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Save failed." });
    } finally { setSaving(false); }
  }

  async function handleRemove() {
    setRemoving(true); setMsg(null);
    try {
      await api.settings.deleteLinkedInCookie();
      setHint(""); setMsg({ type: "ok", text: "LinkedIn cookie removed." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Remove failed." });
    } finally { setRemoving(false); }
  }

  return (
    <SectionCard
      title="LinkedIn Session Cookie"
      description="Enables authenticated scraping of LinkedIn job posts and profile activity feeds. Without this, post-source scanning is limited to public pages only."
    >
      <details className="mb-4">
        <summary className="text-xs text-blue-600 cursor-pointer hover:underline select-none">
          How to get your li_at cookie
        </summary>
        <ol className="mt-2 text-xs text-gray-600 space-y-1 list-decimal list-inside bg-gray-50 rounded p-3 border border-gray-200">
          <li>Open LinkedIn in Chrome and sign in.</li>
          <li>Press F12 &rarr; Application tab &rarr; Cookies &rarr; linkedin.com.</li>
          <li>Find the cookie named <code className="bg-white px-1 rounded border border-gray-200">li_at</code> and copy its value.</li>
          <li>Paste it below. The value is encrypted before storing.</li>
        </ol>
      </details>

      {hint ? (
        <SavedKeyRow label="Saved li_at cookie" hint={hint} onRemove={handleRemove} removing={removing} integration="linkedin" />
      ) : (
        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">li_at Cookie Value</label>
            <PasswordInput value={liAt} onChange={setLiAt} placeholder="AQE..." />
          </div>
          <Button type="submit" loading={saving} loadingText="Saving...">Save LinkedIn Cookie</Button>
        </form>
      )}
      <AlertMessage msg={msg} />
    </SectionCard>
  );
}

// ─── AccioJobs session token ──────────────────────────────────────────────────

function AccioJobsSection() {
  const [token, setToken]       = useState("");
  const [hint, setHint]         = useState("");
  const [saving, setSaving]     = useState(false);
  const [removing, setRemoving] = useState(false);
  const [msg, setMsg]           = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    api.settings.getAccioJobsToken().then((r) => { if (r.configured) setHint(r.hint); }).catch(() => {});
  }, []);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!token.trim()) { setMsg({ type: "err", text: "Token value is required." }); return; }
    setSaving(true); setMsg(null);
    try {
      const r = await api.settings.saveAccioJobsToken(token.trim());
      setHint(r.hint); setToken("");
      setMsg({ type: "ok", text: "AccioJobs token saved. Server-side scraping is now enabled." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Save failed." });
    } finally { setSaving(false); }
  }

  async function handleRemove() {
    setRemoving(true); setMsg(null);
    try {
      await api.settings.deleteAccioJobsToken();
      setHint("");
      setMsg({ type: "ok", text: "Token removed." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Remove failed." });
    } finally { setRemoving(false); }
  }

  return (
    <SectionCard
      title="AccioJobs Session Token"
      description="Enables server-side scraping of the AccioJobs placement portal. Without this, job discovery requires the Chrome extension to be active on the AccioJobs site."
    >
      <details className="mb-4">
        <summary className="text-xs text-blue-600 cursor-pointer hover:underline select-none">
          How to get your AccioJobs token
        </summary>
        <ol className="mt-2 text-xs text-gray-600 space-y-1 list-decimal list-inside bg-gray-50 rounded p-3 border border-gray-200">
          <li>Log in to <code className="bg-white px-1 rounded border border-gray-200">placement.acciojob.com</code> in Chrome.</li>
          <li>Press F12 → Application tab → Cookies → <code className="bg-white px-1 rounded border border-gray-200">acciojob.com</code>.</li>
          <li>Find the cookie named <code className="bg-white px-1 rounded border border-gray-200">acciojob-dps-token</code> and copy its value (a long JWT starting with <code className="bg-white px-1 rounded border border-gray-200">eyJ...</code>).</li>
          <li>Paste it below. The cookie lasts ~1 year and is encrypted before storing.</li>
        </ol>
      </details>

      {hint ? (
        <SavedKeyRow label="Saved token" hint={hint} onRemove={handleRemove} removing={removing} integration="acciojobs" />
      ) : (
        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Session Token (JWT)</label>
            <PasswordInput value={token} onChange={setToken} placeholder="eyJhbGciOi..." />
          </div>
          <Button type="submit" loading={saving} loadingText="Saving...">Save AccioJobs Token</Button>
        </form>
      )}
      <AlertMessage msg={msg} />
    </SectionCard>
  );
}

// ─── Wellfound Bearer token ───────────────────────────────────────────────────

function WellfoundSection() {
  const [token, setToken]       = useState("");
  const [hint, setHint]         = useState("");
  const [saving, setSaving]     = useState(false);
  const [removing, setRemoving] = useState(false);
  const [msg, setMsg]           = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    api.settings.getWellfoundToken().then((r) => { if (r.configured) setHint(r.hint); }).catch(() => {});
  }, []);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!token.trim()) { setMsg({ type: "err", text: "Token value is required." }); return; }
    setSaving(true); setMsg(null);
    try {
      const r = await api.settings.saveWellfoundToken(token.trim());
      setHint(r.hint); setToken("");
      setMsg({ type: "ok", text: "Wellfound token saved. Server-side job discovery is now enabled." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Save failed." });
    } finally { setSaving(false); }
  }

  async function handleRemove() {
    setRemoving(true); setMsg(null);
    try {
      await api.settings.deleteWellfoundToken();
      setHint("");
      setMsg({ type: "ok", text: "Token removed." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Remove failed." });
    } finally { setRemoving(false); }
  }

  return (
    <SectionCard
      title="Wellfound Session"
      description="Required for server-side Wellfound scraping — the public pages are behind bot detection that blocks automated requests from cloud IPs."
    >
      <details className="mb-4" open>
        <summary className="text-xs text-blue-600 cursor-pointer hover:underline select-none">
          How to get your Wellfound session (2 options)
        </summary>
        <div className="mt-2 text-xs text-gray-600 space-y-2 bg-gray-50 rounded p-3 border border-gray-200">
          <p className="font-medium text-gray-700">Get the full cookie string from the Network tab:</p>
          <ol className="space-y-1 list-decimal list-inside">
            <li>Log in to <code className="bg-white px-1 rounded border border-gray-200">wellfound.com</code> in Chrome (on the same machine running this app).</li>
            <li>Press F12 → <strong>Network</strong> tab → filter by <strong>Fetch/XHR</strong> → refresh the page.</li>
            <li>Click any <code className="bg-white px-1 rounded border border-gray-200">graphql</code> request in the list.</li>
            <li>In <strong>Request Headers</strong>, right-click the <code className="bg-white px-1 rounded border border-gray-200">cookie:</code> row → <strong>Copy value</strong>.</li>
            <li>Paste the entire string below. It should contain <code className="bg-white px-1 rounded border border-gray-200">_wellfound=...</code>, <code className="bg-white px-1 rounded border border-gray-200">cf_clearance=...</code>, and <code className="bg-white px-1 rounded border border-gray-200">datadome=...</code>.</li>
          </ol>
          <p className="text-amber-700 bg-amber-50 rounded p-2 border border-amber-200 mt-2">
            Note: These cookies only work from the same network as your browser.
          </p>
        </div>
      </details>

      {hint ? (
        <SavedKeyRow label="Saved session" hint={hint} onRemove={handleRemove} removing={removing} integration="wellfound" />
      ) : (
        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Cookie string or Bearer token</label>
            <PasswordInput value={token} onChange={setToken} placeholder="rl_anonymous_id=...; TAsessionID=...; ..." />
          </div>
          <Button type="submit" loading={saving} loadingText="Saving...">Save Wellfound Session</Button>
        </form>
      )}
      <AlertMessage msg={msg} />
    </SectionCard>
  );
}

// ─── Telegram notifications ───────────────────────────────────────────────────

function TelegramSection() {
  const [botToken, setBotToken] = useState("");
  const [chatId, setChatId]     = useState("");
  const [hint, setHint]         = useState("");
  const [savedChatId, setSavedChatId] = useState("");
  const [saving, setSaving]     = useState(false);
  const [removing, setRemoving] = useState(false);
  const [msg, setMsg]           = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    api.settings.getTelegram()
      .then((r) => { if (r.configured) { setHint(r.bot_token_hint); setSavedChatId(r.chat_id); } })
      .catch(() => {});
  }, []);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!botToken.trim() || !chatId.trim()) {
      setMsg({ type: "err", text: "Both Bot Token and Chat ID are required." });
      return;
    }
    setSaving(true); setMsg(null);
    try {
      const r = await api.settings.saveTelegram(botToken.trim(), chatId.trim());
      setHint(r.bot_token_hint); setSavedChatId(r.chat_id);
      setBotToken(""); setChatId("");
      setMsg({ type: "ok", text: "Telegram notifications configured." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Save failed." });
    } finally { setSaving(false); }
  }

  async function handleRemove() {
    setRemoving(true); setMsg(null);
    try {
      await api.settings.deleteTelegram();
      setHint(""); setSavedChatId("");
      setMsg({ type: "ok", text: "Telegram settings removed." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Remove failed." });
    } finally { setRemoving(false); }
  }

  return (
    <SectionCard
      title="Telegram Notifications"
      description="Receive job match alerts and application status updates via a Telegram bot."
    >
      <details className="mb-4">
        <summary className="text-xs text-blue-600 cursor-pointer hover:underline select-none">
          Setup instructions
        </summary>
        <ol className="mt-2 text-xs text-gray-600 space-y-1 list-decimal list-inside bg-gray-50 rounded p-3 border border-gray-200">
          <li>Open Telegram and search for <strong>@BotFather</strong>.</li>
          <li>Send <code className="bg-white px-1 rounded border border-gray-200">/newbot</code> and follow the prompts to create a bot.</li>
          <li>Copy the bot token (e.g. <code className="bg-white px-1 rounded border border-gray-200">123456:ABC-DEF...</code>).</li>
          <li>Start a chat with your bot, then visit <code className="bg-white px-1 rounded border border-gray-200">api.telegram.org/bot&lt;token&gt;/getUpdates</code> to find your Chat ID.</li>
          <li>Paste both values below.</li>
        </ol>
      </details>

      {hint ? (
        <div className="space-y-2 mb-4">
          <SavedKeyRow label="Bot token" hint={hint} onRemove={handleRemove} removing={removing} integration="telegram" />
          <div className="flex items-center gap-3 p-3 bg-gray-50 rounded-lg border border-gray-200">
            <div className="flex-1">
              <p className="text-xs text-gray-500 mb-0.5">Chat ID</p>
              <p className="text-sm font-mono text-gray-700">{savedChatId}</p>
            </div>
          </div>
        </div>
      ) : (
        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-1">Bot Token</label>
            <PasswordInput value={botToken} onChange={setBotToken} placeholder="123456:ABC-DEF..." />
          </div>
          <FormField
            label="Chat ID"
            type="text"
            value={chatId}
            onChange={(e) => setChatId((e.target as HTMLInputElement).value)}
            placeholder="e.g. 123456789 or -100123456789 for a group"
          />
          <Button type="submit" loading={saving} loadingText="Saving...">Save Telegram Settings</Button>
        </form>
      )}
      <AlertMessage msg={msg} />
    </SectionCard>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

// ─── Gmail Drafts section ─────────────────────────────────────────────────────

function GmailSection() {
  const [status, setStatus] = useState<{ connected: boolean; email: string | null; oauth_configured: boolean } | null>(null);
  const [working, setWorking] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    api.gmail.status().then(setStatus).catch(() => {});
    const params = new URLSearchParams(window.location.search);
    if (params.get("gmail") === "connected") {
      setMsg({ type: "ok", text: "Gmail connected! You can now save HR email drafts directly to your Gmail Drafts folder." });
    }
  }, []);

  async function handleConnect() {
    setWorking(true);
    setMsg(null);
    try {
      const res = await api.gmail.authUrl();
      window.location.href = res.auth_url;
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Could not start Gmail OAuth." });
      setWorking(false);
    }
  }

  async function handleDisconnect() {
    setWorking(true);
    setMsg(null);
    try {
      await api.gmail.disconnect();
      setStatus((s) => (s ? { ...s, connected: false, email: null } : s));
      setMsg({ type: "ok", text: "Gmail disconnected." });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to disconnect." });
    } finally {
      setWorking(false);
    }
  }

  return (
    <SectionCard
      title="Gmail Drafts (HR Outreach)"
      description="Connect your Gmail account (drafts-only permission) so JobBuddy can save tailored HR outreach emails directly into your Gmail Drafts folder—never auto-sent."
    >
      {status?.connected ? (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 bg-green-50 border border-green-200 rounded-lg mb-3">
          <div>
            <p className="text-xs text-green-700 font-medium">Connected Gmail</p>
            <p className="text-sm font-mono text-green-900">{status.email ?? "Connected"}</p>
          </div>
          <Button variant="ghost" size="sm" onClick={handleDisconnect} loading={working} className="text-red-600 hover:text-red-700">
            Disconnect
          </Button>
        </div>
      ) : (
        <div className="space-y-3">
          <Button type="button" onClick={handleConnect} loading={working} loadingText="Redirecting to Google…">
            Connect Gmail (Drafts Only)
          </Button>
          {status && !status.oauth_configured && (
            <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2.5">
              Set <code>GOOGLE_CLIENT_ID</code> and <code>GOOGLE_CLIENT_SECRET</code> in your backend environment to enable Google OAuth.
            </p>
          )}
        </div>
      )}
      <AlertMessage msg={msg} className="mt-3" />
    </SectionCard>
  );
}

const SETTINGS_TABS = [
  { id: "sources" as const, label: "Job Sources & Domains" },
  { id: "keys"    as const, label: "AI & Keys" },
  { id: "cookies" as const, label: "Platform Cookies" },
];

export default function SettingsPage() {
  const [tab, setTab] = useState<typeof SETTINGS_TABS[number]["id"]>("sources");

  useEffect(() => {
    const param = new URLSearchParams(window.location.search).get("tab");
    if (param === "keys" || param === "cookies" || param === "sources") {
      setTab(param);
    }
  }, []);

  return (
    <div>
      <h1 className="font-display text-2xl sm:text-3xl font-bold text-[#1E1B2E] mb-1">
        Settings
      </h1>
      <p className="text-sm text-[#57536E] mb-6">
        Configure your job domains, search preferences, AI providers, and platform integrations.
      </p>

      <div className="flex gap-1.5 mb-6 overflow-x-auto pb-1 border-b border-[#E5DEC9]">
        {SETTINGS_TABS.map(({ id, label }) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`px-4 py-2 text-sm font-medium whitespace-nowrap border-b-2 -mb-px transition-colors ${
              tab === id
                ? "border-[#4F46E5] text-[#4F46E5]"
                : "border-transparent text-[#57536E] hover:text-[#1E1B2E]"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "sources" && (
        <div className="bento-card rounded-2xl p-4 sm:p-6">
          <SearchConfigForm onSaved={() => {}} />
        </div>
      )}

      {tab === "keys" && (
        <>
          <LLMSection />
          <GmailSection />
          <SerpApiSection />
          <TelegramSection />
        </>
      )}

      {tab === "cookies" && (
        <>
          <LinkedInSection />
          <AccioJobsSection />
          <WellfoundSection />
        </>
      )}
    </div>
  );
}
