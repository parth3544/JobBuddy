"use client";
import { Suspense, lazy, useState, useEffect } from "react";
import { api } from "@/lib/api";
import { Button, SectionCard, FormField, AlertMessage } from "@/components/ui";

const SearchConfigForm = lazy(() =>
  import("@/components/jobs/SearchConfigForm").then((m) => ({ default: m.SearchConfigForm }))
);
const LLMSettingsPanel = lazy(() =>
  import("@/components/settings/LLMSettingsPanel").then((m) => ({ default: m.LLMSettingsPanel }))
);

function SettingsTabSkeleton() {
  return (
    <div className="space-y-4 animate-pulse" aria-busy="true" aria-label="Loading settings panel">
      <div className="h-5 bg-gray-200 rounded w-40" />
      <div className="h-10 bg-gray-100 rounded-lg w-full" />
      <div className="h-10 bg-gray-100 rounded-lg w-2/3" />
    </div>
  );
}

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
      <h1 className="font-display text-2xl sm:text-3xl font-bold text-ink mb-1">
        Settings
      </h1>
      <p className="text-sm text-ink-2 mb-6">
        Configure your job domains, search preferences, AI providers, and platform integrations.
      </p>

      <div className="flex gap-1.5 mb-6 overflow-x-auto pb-1 border-b border-line">
        {SETTINGS_TABS.map(({ id, label }) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={`px-4 py-2 text-sm font-medium whitespace-nowrap border-b-2 -mb-px transition-colors ${
              tab === id
                ? "border-fern text-fern"
                : "border-transparent text-ink-2 hover:text-ink"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "sources" && (
        <div className="bento-card rounded-panel p-4 sm:p-6">
          <Suspense fallback={<SettingsTabSkeleton />}>
            <SearchConfigForm onSaved={() => {}} />
          </Suspense>
        </div>
      )}

      {tab === "keys" && (
        <Suspense fallback={<SettingsTabSkeleton />}>
          <LLMSettingsPanel />
          <GmailSection />
          <SerpApiSection />
          <TelegramSection />
        </Suspense>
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
