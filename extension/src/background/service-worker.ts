/**
 * Copilot Service Worker
 *
 * WHY chrome.alarms:
 *   Chrome kills service workers after ~30s of inactivity. setInterval is
 *   destroyed when the worker is killed. chrome.alarms survive worker restarts —
 *   the alarm fires, Chrome wakes the worker, the handler runs.
 *
 * Copilot mode (NOT autopilot):
 *   - Opens one queued job at a time in a new tab
 *   - Sends COPILOT_FILL to the content script → form is filled by AI
 *   - Content script shows a review banner; user submits manually
 *   - On COPILOT_MARK_DONE: mark job done, close tab, open next immediately
 *   - On COPILOT_SKIP:      mark job skipped, close tab, open next immediately
 *   - On COPILOT_BLOCKED:   mark job paused (needs manual Q&A), close tab
 *   - Tab closed by user:   mark job failed, open next
 *   - Stuck timeout (10 min): mark job failed, open next
 */

import { clearExtensionAuthStorage } from "../lib/auth-cleanup";
import { API_BASE } from "../lib/config";

import type {
  ExtensionMessage,
  ApplyRequest,
  ApplyResponse,
  FieldAnswer,
  QAPair,
  CopilotJob,
} from "../types";

// ─── Constants ────────────────────────────────────────────────────────────────

// API_BASE imported from ../lib/config
const ALARM_NAME = "ja-copilot-poll";

const SK = {
  ENABLED:    "copilot_enabled",
  CURRENT_JOB: "copilot_job",
  TAB_ID:     "copilot_tab_id",
  PREV_TAB:   "copilot_prev_tab",
  SDUI_JOB:   "copilot_sdui_job",   // persisted across SW restarts
  STUCK_AT:   "copilot_stuck_at",   // timestamp when current job started
  LAST_FILL:  "copilot_last_fill",  // {key, at} — dedup repeated onUpdated "complete" events
} as const;

const STUCK_TIMEOUT_MS = 10 * 60 * 1000; // 10 minutes

// In-memory lock: prevents two concurrent calls to _processNextJobInner
// within the same worker lifetime. Storage writes are async so the storage
// guard alone isn't sufficient when two startup listeners race.
let _isProcessing = false;

// ─── Logger ───────────────────────────────────────────────────────────────────

const log = {
  info:  (msg: string, ...a: unknown[]) => console.log (`[Copilot] ${msg}`, ...a),
  warn:  (msg: string, ...a: unknown[]) => console.warn(`[Copilot] WARN  ${msg}`, ...a),
  error: (msg: string, ...a: unknown[]) => console.error(`[Copilot] ERROR ${msg}`, ...a),
};

// ─── Alarm (1-min poll loop) ──────────────────────────────────────────────────

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    log.info("Alarm fired — polling queue");
    processNextJob();
  }
});

function startAlarm(): void {
  chrome.alarms.create(ALARM_NAME, { periodInMinutes: 1 });
  processNextJob();
}

function stopAlarm(): void {
  chrome.alarms.clear(ALARM_NAME);
  log.info("Copilot stopped.");
}

// ─── Tab lifecycle ────────────────────────────────────────────────────────────

// When the copilot tab finishes loading, send COPILOT_FILL to the content script.
chrome.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
  if (changeInfo.status !== "complete") return;

  const stored = await chrome.storage.local.get([SK.TAB_ID, SK.CURRENT_JOB]);
  const expected: number | undefined = stored[SK.TAB_ID];
  const job: CopilotJob | undefined = stored[SK.CURRENT_JOB];

  if (!expected || tabId !== expected || !job) return;

  // SPAs and redirect chains fire several "complete" events for one logical
  // load — only send one COPILOT_FILL per (tab, url, job) within 30s, or the
  // form gets filled twice and two review banners stack up.
  const fillKey = `${tabId}|${tab.url}|${job.id}`;
  const { [SK.LAST_FILL]: lastFill } = await chrome.storage.local.get(SK.LAST_FILL);
  if (lastFill?.key === fillKey && Date.now() - lastFill.at < 30_000) {
    log.info(`Tab ${tabId}: duplicate complete event for same URL — ignoring`);
    return;
  }
  await chrome.storage.local.set({ [SK.LAST_FILL]: { key: fillKey, at: Date.now() } });

  log.info(`Tab ${tabId} loaded: ${tab.url?.slice(0, 70)}`);

  // Grace period: let page JS finish (React hydration, LinkedIn SDUI init, etc.)
  await sleep(2500);
  await sendCopilotFillMessage(tabId, job);
});

// User closed the tab manually before finishing. Closing the tab is a choice,
// not an error — record it as a skip so the history stays honest.
chrome.tabs.onRemoved.addListener(async (tabId) => {
  const stored = await chrome.storage.local.get([SK.TAB_ID, SK.CURRENT_JOB]);
  if (stored[SK.TAB_ID] !== tabId || !stored[SK.CURRENT_JOB]) return;

  const job: CopilotJob = stored[SK.CURRENT_JOB];
  log.warn(`Copilot tab ${tabId} closed before completing job ${job.id}`);
  await clearCurrentJob();
  await markJobSkipped(job.id, "Tab closed during review");
  processNextJob();
});

// ─── Service worker startup: restore polling if copilot was enabled ───────────

chrome.runtime.onStartup.addListener(restoreState);
chrome.runtime.onInstalled.addListener(restoreState);

async function restoreState(): Promise<void> {
  const stored = await chrome.storage.local.get([SK.ENABLED]);
  if (stored[SK.ENABLED]) {
    log.info("restoreState: copilot was enabled — restarting alarm");
    startAlarm();
  }
}

// Restore on every worker wake (SW can be killed and restarted mid-session)
chrome.storage.local.get([SK.ENABLED], (result) => {
  if (result[SK.ENABLED]) startAlarm();
});

// ─── Message router ───────────────────────────────────────────────────────────

chrome.runtime.onMessage.addListener(
  (message: ExtensionMessage, sender, sendResponse) => {
    switch (message.type) {

      case "CHECK_LLM_STATUS":
        checkLlmStatus().then(sendResponse);
        return true;

      case "APPLY_REQUEST":
        handleApplyRequest(message.payload).then(sendResponse);
        return true;

      case "GET_AUTH_TOKEN":
        chrome.storage.local.get("auth_token", (r) => {
          sendResponse({ type: "AUTH_TOKEN", token: r.auth_token ?? null });
        });
        return true;

      case "LEARN_QA":
        saveQAPairs(message.pairs).then(sendResponse);
        return true;

      case "QUEUE_JOBS":
        bulkQueueJobs(message.jobs).then(sendResponse);
        return true;

      // ── Copilot result messages from content scripts ─────────────────────

      case "COPILOT_MARK_DONE":
        handleMarkDone(message.jobId, sender.tab?.id).then(() => {
          sendResponse({ ok: true });
        });
        return true;

      case "COPILOT_SKIP":
        handleSkip(message.jobId, sender.tab?.id).then(() => {
          sendResponse({ ok: true });
        });
        return true;

      case "COPILOT_BLOCKED":
        handleBlocked(message.jobId, message.blockedFields, message.error).then(() => {
          sendResponse({ ok: true });
        });
        return true;

      case "COPILOT_OPEN_EXTERNAL": {
        // Content script detected a regular (non-Easy-Apply) link.
        // Close the LinkedIn tab and open the ATS URL as the new tracked tab.
        const { url } = message;
        (async () => {
          const stored = await chrome.storage.local.get(SK.TAB_ID);
          const linkedInTabId: number | undefined = stored[SK.TAB_ID];
          const [prevTab] = await chrome.tabs.query({ active: true, currentWindow: true });
          const newTab = await chrome.tabs.create({ url, active: true });
          if (newTab.id) {
            await chrome.storage.local.set({
              [SK.TAB_ID]: newTab.id,
              [SK.PREV_TAB]: prevTab?.id ?? null,
            });
          }
          if (linkedInTabId) chrome.tabs.remove(linkedInTabId).catch(() => {});
          sendResponse({ ok: true });
        })();
        return true;
      }

      // ── Popup ↔ SW ────────────────────────────────────────────────────────

      case "GET_COPILOT_STATE":
        chrome.storage.local.get([SK.ENABLED, SK.CURRENT_JOB], (r) => {
          sendResponse({
            type: "COPILOT_STATE",
            enabled: !!r[SK.ENABLED],
            currentJob: r[SK.CURRENT_JOB] ?? null,
          });
        });
        return true;

      case "SET_COPILOT":
        setCopilot(message.enabled).then(() => sendResponse({ ok: true }));
        return true;

      case "COPILOT_SKIP_CURRENT": {
        (async () => {
          const stored = await chrome.storage.local.get([SK.CURRENT_JOB, SK.TAB_ID]);
          const job: CopilotJob | undefined = stored[SK.CURRENT_JOB];
          if (job) await handleSkip(job.id, stored[SK.TAB_ID]);
          sendResponse({ ok: !!job });
        })();
        return true;
      }

      case "FOCUS_COPILOT_TAB": {
        (async () => {
          const stored = await chrome.storage.local.get(SK.TAB_ID);
          const tabId: number | undefined = stored[SK.TAB_ID];
          if (tabId) {
            try {
              const tab = await chrome.tabs.update(tabId, { active: true });
              if (tab?.windowId) await chrome.windows.update(tab.windowId, { focused: true });
              sendResponse({ ok: true });
              return;
            } catch { /* tab gone */ }
          }
          sendResponse({ ok: false });
        })();
        return true;
      }

      // ── CDP real-click relay ──────────────────────────────────────────────

      case "CDP_CLICK_APPLY": {
        const tabId = sender.tab?.id;
        if (!tabId) { sendResponse({ type: "CDP_CLICK_DONE", ok: false }); return; }
        cdpClick(tabId, message.x, message.y)
          .then(() => sendResponse({ type: "CDP_CLICK_DONE", ok: true }))
          .catch(() => sendResponse({ type: "CDP_CLICK_DONE", ok: false }));
        return true;
      }
    }
  }
);

// ─── Copilot on/off ───────────────────────────────────────────────────────────

async function setCopilot(enabled: boolean): Promise<void> {
  log.info(`setCopilot: ${enabled}`);
  await chrome.storage.local.set({ [SK.ENABLED]: enabled });
  if (enabled) {
    startAlarm();
  } else {
    stopAlarm();
    // Clear tracking BEFORE closing tab so chrome.tabs.onRemoved doesn't treat it as a user skip
    const stored = await chrome.storage.local.get(SK.TAB_ID);
    await clearCurrentJob();
    if (stored[SK.TAB_ID]) {
      chrome.tabs.remove(stored[SK.TAB_ID]).catch(() => {});
    }
  }
}

// ─── Core copilot loop ────────────────────────────────────────────────────────

async function processNextJob(): Promise<void> {
  if (_isProcessing) return;
  _isProcessing = true;
  try {
    await _processNextJobInner();
  } finally {
    _isProcessing = false;
  }
}

async function _processNextJobInner(): Promise<void> {
  const stored = await chrome.storage.local.get([
    SK.ENABLED, SK.CURRENT_JOB, SK.STUCK_AT, "auth_token",
  ]);

  if (!stored[SK.ENABLED]) return;

  // Detect stuck jobs — if same job has been processing for > 10 min, fail it.
  if (stored[SK.CURRENT_JOB] && stored[SK.STUCK_AT]) {
    const age = Date.now() - (stored[SK.STUCK_AT] as number);
    if (age > STUCK_TIMEOUT_MS) {
      const job: CopilotJob = stored[SK.CURRENT_JOB];
      const tabStored = await chrome.storage.local.get(SK.TAB_ID);
      const tabId: number | undefined = tabStored[SK.TAB_ID];

      // If the user is actively looking at the copilot tab (reading the form,
      // answering manually), extend the timer instead of yanking it away.
      if (tabId) {
        const active = await isTabActive(tabId);
        if (active) {
          log.info(`Job ${job.id} over timeout but its tab is focused — extending timer`);
          await chrome.storage.local.set({ [SK.STUCK_AT]: Date.now() });
          return;
        }
      }

      log.warn(`Job ${job.id} stuck for ${Math.round(age / 60000)} min — marking failed`);
      await clearCurrentJob();
      if (tabId) chrome.tabs.remove(tabId).catch(() => {});
      await markJobFailed(job.id, "Copilot timeout — tab may have been left open without action");
    } else {
      log.info(`processNextJob: job ${stored[SK.CURRENT_JOB]?.id} still in progress — skipping poll`);
      return;
    }
  }

  if (stored[SK.CURRENT_JOB] && !stored[SK.STUCK_AT]) {
    // Job in progress but no timestamp recorded — shouldn't happen, but guard it
    log.info("processNextJob: current job has no timestamp — waiting");
    return;
  }

  const authToken: string | undefined = stored["auth_token"];
  if (!authToken) {
    log.warn("processNextJob: not logged in");
    return;
  }

  try {
    log.info("processNextJob: polling queue...");
    const res = await fetch(`${API_BASE}/jobs/queue?status=queued&limit=1`, {
      headers: { Authorization: `Bearer ${authToken}` },
    });

    if (res.status === 401) {
      log.warn("processNextJob: 401 — token expired, stopping copilot and clearing auth");
      await setCopilot(false);
      await clearExtensionAuthStorage();
      return;
    }
    if (!res.ok) {
      log.error(`processNextJob: queue fetch failed HTTP ${res.status}`);
      return;
    }

    const jobs: Array<{
      id: string; job_url: string; job_title?: string;
      company_name?: string; easy_apply: boolean;
    }> = await res.json();

    if (!jobs.length) {
      log.info("processNextJob: queue empty");
      return;
    }

    const raw = jobs[0];
    const job: CopilotJob = {
      id: raw.id,
      jobUrl: raw.job_url,
      jobTitle: raw.job_title,
      companyName: raw.company_name,
      easyApply: raw.easy_apply,
    };
    log.info(`processNextJob: picked job "${job.jobTitle}" (${job.id})`);

    // Persist job + timestamp BEFORE opening the tab (avoids race with onUpdated)
    await chrome.storage.local.set({
      [SK.CURRENT_JOB]: job,
      [SK.STUCK_AT]: Date.now(),
    });

    // Mark applying in backend immediately so it won't be served to another poll
    await fetch(`${API_BASE}/jobs/queue/${job.id}/applying`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${authToken}` },
    }).catch((e) => log.warn("mark-applying failed (non-fatal)", e));

    const [prevTab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const tab = await chrome.tabs.create({ url: job.jobUrl, active: true });
    log.info(`processNextJob: opened tab ${tab.id}`);

    if (tab.id) {
      await chrome.storage.local.set({
        [SK.TAB_ID]: tab.id,
        [SK.PREV_TAB]: prevTab?.id ?? null,
      });
    }

  } catch (err) {
    log.error("processNextJob: unexpected error", err);
    await clearCurrentJob();
  }
}

// ─── Send COPILOT_FILL to content script ──────────────────────────────────────

async function sendCopilotFillMessage(tabId: number, job: CopilotJob): Promise<void> {
  const msg: ExtensionMessage = { type: "COPILOT_FILL", job };

  // Attempt up to 3 times with increasing back-off
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      await chrome.tabs.sendMessage(tabId, msg);
      log.info(`sendCopilotFillMessage: sent OK (attempt ${attempt})`);
      return;
    } catch (err) {
      log.warn(`sendCopilotFillMessage: attempt ${attempt} failed — ${String(err)}`);
      if (attempt < 3) await sleep(1500 * attempt);
    }
  }

  // Fallback: programmatically inject the content script and retry once
  log.info(`sendCopilotFillMessage: trying programmatic injection on tab ${tabId}`);
  try {
    const tab = await chrome.tabs.get(tabId);
    const isLinkedIn = tab.url?.includes("linkedin.com") ?? false;
    const file = isLinkedIn ? "src/content/linkedin.js" : "src/content/generic.js";
    await chrome.scripting.executeScript({ target: { tabId }, files: [file] });
    await sleep(800);
    await chrome.tabs.sendMessage(tabId, msg);
    log.info("sendCopilotFillMessage: injection-retry succeeded");
    return;
  } catch (err) {
    log.error(`sendCopilotFillMessage: all attempts failed — ${String(err)}`);
  }

  // Give up — close tab and fail the job
  await markJobFailed(
    job.id,
    "Content script not reachable — check extension permissions for this site"
  );
  await clearCurrentJob();
  chrome.tabs.remove(tabId).catch(() => {});
  processNextJob();
}

// ─── Result handlers ──────────────────────────────────────────────────────────

async function handleMarkDone(jobId: string, callerTabId?: number): Promise<void> {
  log.info(`handleMarkDone: job=${jobId}`);
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (auth_token) {
    await fetch(`${API_BASE}/jobs/queue/${jobId}/done`, {
      method: "POST",
      headers: { Authorization: `Bearer ${auth_token}` },
    }).catch(() => {});
  }
  // Clear tracking BEFORE closing tab so chrome.tabs.onRemoved doesn't overwrite "done" with "skipped"
  await clearCurrentJob();
  await closeCopilotTab(callerTabId);
  // Open the next job immediately — don't wait for the alarm
  processNextJob();
}

async function handleSkip(jobId: string, callerTabId?: number): Promise<void> {
  log.info(`handleSkip: job=${jobId}`);
  await markJobSkipped(jobId, "Skipped from copilot review banner");
  await clearCurrentJob();
  await closeCopilotTab(callerTabId);
  processNextJob();
}

async function handleBlocked(
  jobId: string,
  blockedFields: string[],
  error: string | undefined
): Promise<void> {
  log.info(`handleBlocked: job=${jobId} fields=${blockedFields.join(", ")}`);
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (auth_token) {
    await fetch(`${API_BASE}/jobs/queue/${jobId}/paused`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth_token}` },
      body: JSON.stringify({ blocked_fields: blockedFields, error_message: error }),
    }).catch(() => {});
  }
  // Don't close the tab — user needs to fill the blocked fields manually.
  // Switch focus back to where the user was.
  const stored = await chrome.storage.local.get(SK.PREV_TAB);
  if (stored[SK.PREV_TAB]) {
    chrome.tabs.update(stored[SK.PREV_TAB], { active: true }).catch(() => {});
  }
  // Clear tracking so the next poll picks a different job
  await clearCurrentJob();
}

async function markJobFailed(jobId: string, reason: string): Promise<void> {
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (!auth_token || !jobId) return;
  await fetch(
    `${API_BASE}/jobs/queue/${jobId}/failed?reason=${encodeURIComponent(reason)}`,
    { method: "POST", headers: { Authorization: `Bearer ${auth_token}` } }
  ).catch(() => {});
}

async function markJobSkipped(jobId: string, reason: string): Promise<void> {
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (!auth_token || !jobId) return;
  await fetch(
    `${API_BASE}/jobs/queue/${jobId}/skipped?reason=${encodeURIComponent(reason)}`,
    { method: "POST", headers: { Authorization: `Bearer ${auth_token}` } }
  ).catch(() => {});
}

/** True when the tab is the active tab of the currently focused window. */
async function isTabActive(tabId: number): Promise<boolean> {
  try {
    const tab = await chrome.tabs.get(tabId);
    if (!tab.active) return false;
    const win = await chrome.windows.get(tab.windowId);
    return !!win.focused;
  } catch {
    return false; // tab already gone
  }
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

async function closeCopilotTab(callerTabId?: number): Promise<void> {
  const stored = await chrome.storage.local.get([SK.TAB_ID, SK.PREV_TAB]);
  // Return focus to where the user was before copilot opened this tab
  if (stored[SK.PREV_TAB]) {
    chrome.tabs.update(stored[SK.PREV_TAB], { active: true }).catch(() => {});
  }
  const tabId = callerTabId ?? stored[SK.TAB_ID];
  if (tabId) {
    // Brief delay so the content script's success toast is visible before close
    setTimeout(() => chrome.tabs.remove(tabId).catch(() => {}), 700);
  }
}

async function clearCurrentJob(): Promise<void> {
  await chrome.storage.local.remove([
    SK.CURRENT_JOB, SK.TAB_ID, SK.PREV_TAB, SK.STUCK_AT, SK.SDUI_JOB, SK.LAST_FILL,
  ]);
  _isProcessing = false;
}

// ─── Job discovery: bulk queue ─────────────────────────────────────────────────

async function bulkQueueJobs(
  jobs: Array<{
    jobUrl: string; jobTitle?: string; companyName?: string; location?: string;
    salaryText?: string; descriptionSnippet?: string; easyApply: boolean; source: string;
  }>
): Promise<ExtensionMessage> {
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (!auth_token) return { type: "QUEUE_JOBS_DONE", added: 0, skipped: 0 };

  try {
    const res = await fetch(`${API_BASE}/jobs/queue/bulk`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth_token}` },
      body: JSON.stringify({
        jobs: jobs.map((j) => ({
          job_url: j.jobUrl,
          job_title: j.jobTitle,
          company_name: j.companyName,
          location: j.location,
          salary_text: j.salaryText,
          description_snippet: j.descriptionSnippet,
          easy_apply: j.easyApply,
          source: j.source,
        })),
      }),
    });
    if (!res.ok) return { type: "QUEUE_JOBS_DONE", added: 0, skipped: 0 };
    const data = await res.json();
    return { type: "QUEUE_JOBS_DONE", added: data.added ?? 0, skipped: data.skipped ?? 0 };
  } catch {
    return { type: "QUEUE_JOBS_DONE", added: 0, skipped: 0 };
  }
}

// ─── Q&A save ─────────────────────────────────────────────────────────────────

async function saveQAPairs(pairs: QAPair[]): Promise<ExtensionMessage> {
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (!auth_token) return { type: "LEARN_QA_DONE", saved: 0 };

  let saved = 0;
  for (const { question, answer } of pairs) {
    try {
      const res = await fetch(`${API_BASE}/profile/qa`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth_token}` },
        body: JSON.stringify({ question, answer, category: "user" }),
      });
      if (res.ok) saved++;
    } catch { /* continue */ }
  }
  return { type: "LEARN_QA_DONE", saved };
}

// ─── LLM status check ─────────────────────────────────────────────────────────

async function checkLlmStatus(): Promise<ExtensionMessage> {
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (!auth_token) {
    return {
      type: "LLM_STATUS",
      configured: false,
      hint: "Not logged in — open the popup to sign in.",
    };
  }
  try {
    const res = await fetch(`${API_BASE}/settings/llm`, {
      headers: { Authorization: `Bearer ${auth_token}` },
    });
    if (res.status === 404 || res.status === 400) {
      return {
        type: "LLM_STATUS",
        configured: false,
        hint: "No AI key saved — go to Settings to add your API key.",
      };
    }
    if (!res.ok) {
      return {
        type: "LLM_STATUS",
        configured: false,
        hint: `Backend error (${res.status}) — is it running?`,
      };
    }
    const data = await res.json();
    return {
      type: "LLM_STATUS",
      configured: true,
      provider: data.provider,
      hint: `${data.provider} · ${data.model_name}`,
    };
  } catch {
    return {
      type: "LLM_STATUS",
      configured: false,
      hint: "Cannot reach backend — is it running?",
    };
  }
}

// ─── Apply request relay ──────────────────────────────────────────────────────

async function handleApplyRequest(payload: ApplyRequest): Promise<ExtensionMessage> {
  const { auth_token } = await chrome.storage.local.get("auth_token");
  if (!auth_token) {
    return {
      type: "APPLY_ERROR",
      error: "Not authenticated — open the popup to sign in.",
    };
  }

  try {
    const res = await fetch(`${API_BASE}/apply/`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth_token}` },
      body: JSON.stringify({
        job_url: payload.jobUrl,
        job_title: payload.jobTitle,
        company_name: payload.companyName,
        platform: payload.platform,
        form_fields: payload.formFields.map((f) => ({
          label: f.label,
          field_type: f.fieldType,
          options: f.options,
          required: f.required,
        })),
      }),
    });

    if (!res.ok) {
      const text = await res.text();
      return { type: "APPLY_ERROR", error: `Backend error (${res.status}): ${text}` };
    }

    const raw = await res.json();
    const data: ApplyResponse = {
      applicationId: raw.application_id,
      answers: (raw.answers ?? []).map(
        (a: { label: string; value: string | string[]; confidence: number; reasoning?: string }): FieldAnswer => ({
          label: a.label,
          value: a.value,
          confidence: a.confidence,
          reasoning: a.reasoning,
        })
      ),
      lowConfidenceFields: raw.low_confidence_fields ?? [],
    };
    return { type: "APPLY_RESPONSE", payload: data };
  } catch (e) {
    return { type: "APPLY_ERROR", error: `Network error: ${String(e)}` };
  }
}

// ─── CDP real-click ───────────────────────────────────────────────────────────

/**
 * Dispatch a real OS-level mouse click at (x, y) via the Chrome DevTools Protocol.
 * CDP events have isTrusted=true — indistinguishable from a physical click.
 * Used as a fallback when simulateClick() is blocked by LinkedIn's isTrusted guard.
 *
 * Side-effect: briefly shows the "DevTools is debugging" infobar while attached.
 */
async function cdpClick(tabId: number, x: number, y: number): Promise<void> {
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
  } catch (e) {
    log.warn(`cdpClick: attach failed for tab ${tabId} — ${String(e)}`);
    return;
  }
  try {
    const base = { x, y, button: "left" as const, clickCount: 1, modifiers: 0 };
    await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { ...base, type: "mouseMoved" });
    await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { ...base, type: "mousePressed" });
    await chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { ...base, type: "mouseReleased" });
    log.info(`cdpClick: clicked (${Math.round(x)}, ${Math.round(y)}) on tab ${tabId}`);
  } finally {
    await chrome.debugger.detach({ tabId }).catch(() => {});
  }
}

// ─── Utility ──────────────────────────────────────────────────────────────────

function sleep(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}
