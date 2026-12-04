/**
 * Popup — Copilot mode controller
 *
 * State machine:
 *   view-login  → user not authenticated
 *   view-main   → authenticated; shows copilot toggle, queue stats, AI status
 */

import { logoutExtensionSession } from "../lib/auth-cleanup";
import { API_BASE, APP_BASE } from "../lib/config";

// ─── DOM refs ─────────────────────────────────────────────────────────────────

const viewLogin   = document.getElementById("view-login")!;
const viewMain    = document.getElementById("view-main")!;
const emailInput  = document.getElementById("email")       as HTMLInputElement;
const passInput   = document.getElementById("password")    as HTMLInputElement;
const loginBtn    = document.getElementById("login-btn")!;
const loginError  = document.getElementById("login-error")!;
const logoutBtn   = document.getElementById("logout-btn")!;
const dashBtn     = document.getElementById("dashboard-btn")!;
const userEmailEl = document.getElementById("user-email")!;

const copilotToggle    = document.getElementById("copilot-toggle") as HTMLInputElement;
const cpDot            = document.getElementById("cp-dot")!;
const cpStatus         = document.getElementById("cp-status")!;
const cpSub            = document.getElementById("cp-sub")!;
const currentJobBox    = document.getElementById("current-job-box")!;
const currentJobTitle  = document.getElementById("current-job-title")!;
const currentJobCompany = document.getElementById("current-job-company")!;

const statQueued = document.getElementById("stat-queued")!;
const statDone   = document.getElementById("stat-done")!;
const statPaused = document.getElementById("stat-paused")!;
const statPausedBox = document.getElementById("stat-paused-box")!;
const gotoJobBtn = document.getElementById("goto-job-btn")!;
const skipJobBtn = document.getElementById("skip-job-btn")!;

const aiBadge = document.getElementById("ai-badge")!;
const aiText  = document.getElementById("ai-text")!;
const syncSessionsBtn = document.getElementById("sync-sessions-btn")!;
const syncStatusEl    = document.getElementById("sync-status")!;

// ─── Boot ─────────────────────────────────────────────────────────────────────

let _liveRefresh: ReturnType<typeof setInterval> | null = null;

async function init() {
  const { auth_token, user_email } = await chrome.storage.local.get([
    "auth_token", "user_email",
  ]);
  if (auth_token) {
    showMain(user_email ?? "");
    await Promise.all([refreshCopilotState(), refreshStats(auth_token), refreshLlmStatus()]);
    startLiveRefresh(auth_token);
  } else {
    showLogin();
  }
}

// Keep state/stats current while the popup stays open — the copilot moves
// between jobs in the background and the user shouldn't have to reopen.
function startLiveRefresh(authToken: string) {
  if (_liveRefresh) clearInterval(_liveRefresh);
  _liveRefresh = setInterval(() => {
    refreshCopilotState();
    refreshStats(authToken);
  }, 3000);
}

function showLogin() {
  viewLogin.classList.remove("hidden");
  viewMain.classList.add("hidden");
}

function showMain(email: string) {
  viewLogin.classList.add("hidden");
  viewMain.classList.remove("hidden");
  userEmailEl.textContent = email;
}

// ─── Copilot state ────────────────────────────────────────────────────────────

function refreshCopilotState(): Promise<void> {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage({ type: "GET_COPILOT_STATE" }, (resp) => {
      if (!resp) { resolve(); return; }
      const enabled: boolean = resp.enabled ?? false;
      const currentJob = resp.currentJob ?? null;
      copilotToggle.checked = enabled;
      updateCopilotUI(enabled, currentJob);
      resolve();
    });
  });
}

function updateCopilotUI(
  enabled: boolean,
  currentJob: { jobTitle?: string; companyName?: string } | null
) {
  if (enabled) {
    cpDot.className = "dot dot-green dot-pulse";
    cpStatus.textContent = "On";
    if (currentJob) {
      cpSub.textContent = "Filling form…";
      currentJobBox.classList.remove("hidden");
      currentJobTitle.textContent = currentJob.jobTitle ?? "Untitled Job";
      currentJobCompany.textContent = currentJob.companyName
        ? `@ ${currentJob.companyName}`
        : "";
    } else {
      cpSub.textContent = "Polling queue every minute…";
      currentJobBox.classList.add("hidden");
    }
  } else {
    cpDot.className = "dot dot-gray";
    cpStatus.textContent = "Off";
    cpSub.textContent = "Enable to auto-fill queued jobs";
    currentJobBox.classList.add("hidden");
  }
}

copilotToggle.addEventListener("change", async () => {
  const enabled = copilotToggle.checked;
  chrome.runtime.sendMessage({ type: "SET_COPILOT", enabled }, () => {
    updateCopilotUI(enabled, null);
  });

  // Sync setting to backend so it persists across sessions
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (!auth_token) return;
  try {
    const cfgRes = await fetch(`${API_BASE}/jobs/config`, {
      headers: { Authorization: `Bearer ${auth_token}` },
    });
    if (cfgRes.ok) {
      const cfg = await cfgRes.json();
      await fetch(`${API_BASE}/jobs/config`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth_token}` },
        body: JSON.stringify({ ...cfg, auto_pilot_enabled: enabled }),
      });
    }
  } catch { /* best-effort */ }

  // Refresh stats a moment after toggling
  setTimeout(() => refreshStats(auth_token), 600);
});

// If the user enabled copilot from the dashboard, reflect that here on open
async function syncCopilotFromBackend(authToken: string): Promise<void> {
  try {
    const res = await fetch(`${API_BASE}/jobs/config`, {
      headers: { Authorization: `Bearer ${authToken}` },
    });
    if (!res.ok) return;
    const cfg = await res.json();
    const backendEnabled: boolean = cfg.auto_pilot_enabled ?? false;

    chrome.runtime.sendMessage({ type: "GET_COPILOT_STATE" }, (resp) => {
      const swEnabled: boolean = resp?.enabled ?? false;
      if (backendEnabled && !swEnabled) {
        chrome.runtime.sendMessage({ type: "SET_COPILOT", enabled: true });
        copilotToggle.checked = true;
        updateCopilotUI(true, null);
      }
    });
  } catch { /* backend not reachable */ }
}

// ─── Queue stats ──────────────────────────────────────────────────────────────

async function refreshStats(authToken: string): Promise<void> {
  try {
    const res = await fetch(`${API_BASE}/jobs/queue/stats`, {
      headers: { Authorization: `Bearer ${authToken}` },
    });
    if (!res.ok) return;
    const s = await res.json();
    statQueued.textContent = String(s.queued  ?? 0);
    statDone.textContent   = String(s.done    ?? 0);
    statPaused.textContent = String(s.paused  ?? 0);
  } catch { /* backend not reachable — leave dashes */ }
}

// ─── LLM status ───────────────────────────────────────────────────────────────

function refreshLlmStatus(): Promise<void> {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage({ type: "CHECK_LLM_STATUS" }, (resp) => {
      if (!resp || resp.type !== "LLM_STATUS") { resolve(); return; }
      if (resp.configured) {
        aiBadge.className = "ai-badge ok";
        aiText.textContent = `AI: ${resp.hint ?? resp.provider ?? "Configured"}`;
      } else {
        aiBadge.className = "ai-badge warn";
        aiText.textContent = resp.hint ?? "AI not configured";
      }
      resolve();
    });
  });
}

// ─── Login ────────────────────────────────────────────────────────────────────

loginBtn.addEventListener("click", async () => {
  const email    = emailInput.value.trim();
  const password = passInput.value;
  if (!email || !password) return;

  loginBtn.textContent = "Signing in…";
  loginBtn.setAttribute("disabled", "");
  loginError.classList.remove("show");
  loginError.textContent = "";

  try {
    const res = await fetch(`${API_BASE}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) {
      let msg = "Invalid email or password.";
      try { const j = await res.json(); msg = j.detail ?? msg; } catch { /* use default */ }
      loginError.textContent = msg;
      loginError.classList.add("show");
      return;
    }
    const { access_token } = await res.json();
    await chrome.storage.local.set({ auth_token: access_token, user_email: email });
    showMain(email);
    await Promise.all([
      refreshCopilotState(),
      refreshStats(access_token),
      refreshLlmStatus(),
    ]);
    await syncCopilotFromBackend(access_token);
  } catch {
    loginError.textContent = "Could not reach backend — is it running?";
    loginError.classList.add("show");
  } finally {
    loginBtn.textContent = "Sign In";
    loginBtn.removeAttribute("disabled");
  }
});

// Allow Enter key in password field to submit
passInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") loginBtn.click();
});

// ─── Logout ───────────────────────────────────────────────────────────────────

logoutBtn.addEventListener("click", async () => {
  // Stop copilot before signing out
  await logoutExtensionSession();
  showLogin();
});

// ─── Dashboard ────────────────────────────────────────────────────────────────

dashBtn.addEventListener("click", () => {
  chrome.tabs.create({ url: `${APP_BASE}/jobs` });
});

syncSessionsBtn.addEventListener("click", async () => {
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (!auth_token) return;
  syncSessionsBtn.setAttribute("disabled", "");
  syncStatusEl.classList.remove("hidden");
  syncStatusEl.textContent = "Syncing browser cookies…";
  const synced: string[] = [];

  try {
    const liCookies = await chrome.cookies.getAll({ domain: "linkedin.com", name: "li_at" });
    if (liCookies.length > 0 && liCookies[0].value) {
      const r = await fetch(`${API_BASE}/settings/linkedin-cookie`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth_token}` },
        body: JSON.stringify({ li_at_cookie: liCookies[0].value }),
      });
      if (r.ok) synced.push("LinkedIn");
    }

    const wfCookies = await chrome.cookies.getAll({ domain: "wellfound.com" });
    if (wfCookies.length > 0) {
      const cookieHeader = wfCookies.map((c) => `${c.name}=${c.value}`).join("; ");
      const r = await fetch(`${API_BASE}/settings/wellfound-token`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth_token}` },
        body: JSON.stringify({ token: cookieHeader }),
      });
      if (r.ok) synced.push("Wellfound");
    }

    syncStatusEl.textContent = synced.length > 0
      ? `✓ Synced: ${synced.join(", ")}`
      : "No logged-in LinkedIn/Wellfound cookies found in Chrome.";
  } catch {
    syncStatusEl.textContent = "⚠ Failed to sync cookies.";
  } finally {
    syncSessionsBtn.removeAttribute("disabled");
  }
});

// Paused jobs need the user's answers — jump straight to the Needs Answer tab.
statPausedBox.addEventListener("click", () => {
  chrome.tabs.create({ url: `${APP_BASE}/jobs?tab=needs-answer` });
});

// ─── Current-job controls ─────────────────────────────────────────────────────

gotoJobBtn.addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "FOCUS_COPILOT_TAB" });
});

skipJobBtn.addEventListener("click", () => {
  skipJobBtn.setAttribute("disabled", "");
  chrome.runtime.sendMessage({ type: "COPILOT_SKIP_CURRENT" }, async () => {
    skipJobBtn.removeAttribute("disabled");
    await refreshCopilotState();
    const { auth_token } = await chrome.storage.local.get("auth_token");
    if (auth_token) refreshStats(auth_token);
  });
});

// ─── Init ─────────────────────────────────────────────────────────────────────

init().then(async () => {
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (auth_token) syncCopilotFromBackend(auth_token);
});
