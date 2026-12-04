/**
 * LinkedIn Content Script — Copilot Mode
 *
 * DETECTION STRATEGY:
 *   Watch document.body for added/removed nodes + attribute changes.
 *   Any element with role="dialog" containing form inputs is the Easy Apply modal.
 *
 * COPILOT FLOW (triggered by COPILOT_FILL from the service worker):
 *   1. Find or click the Easy Apply button to open the modal
 *   2. Fill each page of the modal with AI answers
 *   3. Auto-advance through "Next" pages
 *   4. On the final page: show a review banner with "✓ Mark Done" and "✗ Skip"
 *   5. User submits the form manually, then clicks "Mark Done"
 *
 * SDUI FLOW:
 *   LinkedIn's new Easy Apply navigates to /apply/ via pushState (not a real
 *   page load). A MutationObserver watches for URL changes and resumes the fill.
 */

import type { FormField, ExtensionMessage, CopilotJob, QAPair } from "../types";
import {
  fillForm,
  fillField,
  findForwardButton,
  collectFilledQAPairs,
  getChoiceOptionLabel,
  escapeHtml,
} from "./form-filler";

const FILL_BTN_ID     = "ja-fill-btn";
const FALLBACK_BTN_ID = "ja-fill-btn-fallback";

let activeModal: HTMLElement | null = null;
let innerObserver: MutationObserver | null = null;
let isFillingForm = false;

// ─── Modal detection ──────────────────────────────────────────────────────────

function isApplyModal(el: HTMLElement): boolean {
  const role = el.getAttribute("role");
  if (role !== "dialog" && role !== "alertdialog") return false;
  return el.querySelector("input, select, textarea, fieldset") !== null;
}

function findOpenApplyModal(): HTMLElement | null {
  const dialogs = Array.from(document.querySelectorAll<HTMLElement>('[role="dialog"], [role="alertdialog"]'));
  for (const d of dialogs) {
    if (isApplyModal(d)) return d;
  }
  return null;
}

// ─── Observer logic ───────────────────────────────────────────────────────────

function onModalOpen(modal: HTMLElement) {
  document.getElementById(FALLBACK_BTN_ID)?.remove();
  if (modal === activeModal) return;
  activeModal = modal;

  innerObserver?.disconnect();
  innerObserver = new MutationObserver((mutations) => {
    if (isFillingForm) return;
    const hasNew = mutations.some((m) =>
      Array.from(m.addedNodes).some(
        (n) => n instanceof HTMLElement &&
          n.querySelector("input, select, textarea, fieldset") !== null
      )
    );
    if (hasNew) setTimeout(() => injectFillButton(modal), 400);
  });
  innerObserver.observe(modal, { childList: true, subtree: true });
  injectFillButton(modal);
}

function onModalClose() {
  document.getElementById(FILL_BTN_ID)?.remove();
  document.getElementById("ja-error-banner")?.remove();
  innerObserver?.disconnect();
  innerObserver = null;
  activeModal = null;
  injectFallbackButton();
}

function init() {
  // Outer observer: detect modal open/close
  const outerObserver = new MutationObserver((mutations) => {
    for (const m of mutations) {
      for (const node of Array.from(m.addedNodes)) {
        if (!(node instanceof HTMLElement)) continue;
        if (isApplyModal(node)) { onModalOpen(node); continue; }
        const inner = node.querySelector<HTMLElement>('[role="dialog"], [role="alertdialog"]');
        if (inner && isApplyModal(inner)) onModalOpen(inner);
      }
      for (const node of Array.from(m.removedNodes)) {
        if (activeModal && node instanceof HTMLElement &&
            (node === activeModal || node.contains(activeModal))) {
          onModalClose();
        }
      }
      if (m.type === "attributes" && m.target instanceof HTMLElement) {
        const el = m.target;
        const hidden = el.getAttribute("aria-hidden");
        if (hidden === "false") {
          if (isApplyModal(el)) onModalOpen(el);
          else {
            const inner = el.querySelector<HTMLElement>('[role="dialog"], [role="alertdialog"]');
            if (inner && isApplyModal(inner)) onModalOpen(inner);
          }
        } else if (hidden === "true" && (el === activeModal || activeModal && el.contains(activeModal))) {
          onModalClose();
        }
      }
    }
  });
  outerObserver.observe(document.body, {
    childList: true, subtree: true,
    attributes: true, attributeFilter: ["aria-hidden", "style", "class"],
  });

  injectFallbackButton();

  const existing = findOpenApplyModal();
  if (existing) onModalOpen(existing);

  startModalPolling();
  registerCopilotListener();

  // SDUI: LinkedIn pushState navigation to /apply/ — tabs.onUpdated doesn't fire.
  // Persist the pending job to storage so we survive SW restarts.
  let _prevUrl = window.location.href;
  new MutationObserver(() => {
    const url = window.location.href;
    if (url === _prevUrl) return;
    _prevUrl = url;
    if (url.includes("/apply/")) {
      chrome.storage.local.get("copilot_sdui_job", (r) => {
        const pending = r["copilot_sdui_job"] as
          { job: CopilotJob } | undefined;
        if (!pending) return;
        chrome.storage.local.remove("copilot_sdui_job");
        log(`SDUI navigation detected → resuming copilot fill`);
        handleCopilotFill(pending.job).catch((err) => {
          chrome.runtime.sendMessage({
            type: "COPILOT_BLOCKED",
            jobId: pending.job.id,
            error: String(err),
            blockedFields: [],
          });
        });
      });
    }
  }).observe(document.documentElement, { subtree: true, childList: true });
}

// ─── Modal polling (belt-and-suspenders) ─────────────────────────────────────

function startModalPolling() {
  let empty = 0;
  const t = setInterval(() => {
    if (activeModal) { empty = 0; return; }
    const m = findOpenApplyModal();
    if (m) { empty = 0; onModalOpen(m); }
    else if (++empty > 750) clearInterval(t); // ~10 min
  }, 800);
}

// ─── Fallback "AI Fill" button (shown on all LinkedIn pages) ─────────────────

function injectFallbackButton() {
  if (document.getElementById(FALLBACK_BTN_ID)) return;

  const btn = document.createElement("button");
  btn.id = FALLBACK_BTN_ID;
  btn.textContent = "AI Fill";
  btn.setAttribute("aria-label", "Fill Easy Apply form with AI");
  btn.style.cssText = css([
    "position:fixed", "bottom:24px", "right:24px", "z-index:2147483647",
    "background:#2563eb", "color:#fff", "border:none", "border-radius:20px",
    "padding:8px 18px", "font-size:13px", "font-weight:600", "cursor:pointer",
    "box-shadow:0 2px 10px rgba(0,0,0,0.25)", "transition:background 0.15s",
    "opacity:0.75",
  ]);
  btn.title = "Click Easy Apply on the job first, then click this button";
  btn.onmouseenter = () => { btn.style.background = "#1d4ed8"; btn.style.opacity = "1"; };
  btn.onmouseleave = () => { btn.style.background = "#2563eb"; btn.style.opacity = "0.75"; };

  btn.onclick = async () => {
    const modal = activeModal ?? findOpenApplyModal();
    if (modal) { onModalOpen(modal); injectFillButton(modal); return; }

    const applyBtn = findApplyButton();
    if (!applyBtn) {
      flashBtn(btn, "No Apply button found", "#d97706");
      return;
    }
    btn.textContent = "Opening Easy Apply…";
    applyBtn.scrollIntoView({ behavior: "smooth", block: "center" });
    await sleep(300);
    simulateClick(applyBtn);

    const opened = await waitForModal(5000);
    if (opened) { onModalOpen(opened); injectFillButton(opened); btn.textContent = "AI Fill"; return; }

    const isAnchor = applyBtn instanceof HTMLAnchorElement || applyBtn.tagName === "A";
    if (!isAnchor) {
      btn.textContent = "Retrying…";
      await requestCdpClick(applyBtn);
      const openedCdp = await waitForModal(5000);
      if (openedCdp) { onModalOpen(openedCdp); injectFillButton(openedCdp); btn.textContent = "AI Fill"; return; }
    }

    if (isAnchor) { btn.remove(); return; } // SDUI navigation — page will change
    flashBtn(btn, "Modal did not open — try again", "#d97706");
  };

  document.body.appendChild(btn);
}

function flashBtn(btn: HTMLButtonElement, text: string, color: string) {
  btn.textContent = text;
  btn.style.background = color;
  setTimeout(() => { btn.textContent = "AI Fill"; btn.style.background = "#2563eb"; }, 2500);
}

// ─── Fill button (inside modal) ───────────────────────────────────────────────

function injectFillButton(modal: HTMLElement) {
  document.getElementById(FILL_BTN_ID)?.remove();

  const fields = extractFormFields(modal);
  if (fields.length === 0) return;

  const btn = document.createElement("button");
  btn.id = FILL_BTN_ID;
  btn.textContent = "AI Fill";
  btn.setAttribute("aria-label", "Fill form with AI");
  btn.style.cssText = css([
    "position:fixed", "bottom:80px", "right:24px", "z-index:2147483647",
    "background:#2563eb", "color:#fff", "border:none", "border-radius:20px",
    "padding:8px 18px", "font-size:13px", "font-weight:600", "cursor:pointer",
    "box-shadow:0 2px 10px rgba(0,0,0,0.25)", "transition:background 0.15s",
  ]);
  btn.onmouseenter = () => (btn.style.background = "#1d4ed8");
  btn.onmouseleave = () => (btn.style.background = "#2563eb");
  btn.onclick = () => handleManualFillRequest(modal, btn, fields);
  document.body.appendChild(btn);
}

// ─── Manual fill (user clicked "AI Fill") ────────────────────────────────────

async function handleManualFillRequest(
  modal: HTMLElement,
  btn: HTMLButtonElement,
  fields: FormField[]
) {
  btn.textContent = "Thinking…";
  btn.disabled = true;

  // Check AI configuration first
  const llmStatus = await new Promise<ExtensionMessage>((resolve) => {
    chrome.runtime.sendMessage({ type: "CHECK_LLM_STATUS" }, resolve);
  });
  if (llmStatus.type === "LLM_STATUS" && !llmStatus.configured) {
    showErrorBanner(modal, llmStatus.hint ?? "AI not configured — add an API key in Settings.");
    btn.textContent = "AI Fill";
    btn.disabled = false;
    return;
  }

  const jobTitle = getJobTitle();
  const companyName = getCompanyName();

  const msg: ExtensionMessage = {
    type: "APPLY_REQUEST",
    payload: {
      jobUrl: window.location.href,
      jobTitle,
      companyName,
      platform: "linkedin",
      formFields: fields.map(({ element: _el, ...rest }) => rest),
    },
  };

  const timeout = setTimeout(() => {
    btn.remove();
    showErrorBanner(modal, "Request timed out — backend may be slow or not running.");
  }, 45_000);

  chrome.runtime.sendMessage(msg, (response: ExtensionMessage) => {
    clearTimeout(timeout);
    if (chrome.runtime.lastError) {
      showErrorBanner(modal, chrome.runtime.lastError.message ?? "Extension error");
      btn.remove();
      return;
    }
    btn.remove();
    if (response?.type === "APPLY_RESPONSE") {
      isFillingForm = true;
      fillForm(modal, fields, response.payload);
      isFillingForm = false;
    } else if (response?.type === "APPLY_ERROR") {
      showErrorBanner(modal, parseError(response.error));
    }
  });
}

// ─── Copilot listener (registered once to avoid duplicate listeners) ──────────

function registerCopilotListener() {
  chrome.runtime.onMessage.addListener(
    (message: ExtensionMessage, _sender, sendResponse) => {
      if (message.type !== "COPILOT_FILL") return;
      handleCopilotFill(message.job)
        .then(() => sendResponse({ ok: true }))
        .catch((err) => {
          chrome.runtime.sendMessage({
            type: "COPILOT_BLOCKED",
            jobId: message.job.id,
            error: String(err),
            blockedFields: [],
          });
          sendResponse({ ok: false });
        });
      return true; // async response
    }
  );
}

// ─── Copilot fill flow ────────────────────────────────────────────────────────

async function handleCopilotFill(job: CopilotJob): Promise<void> {
  // SDUI flow: LinkedIn pushed state to /apply/ — fill the full page as a form
  if (window.location.pathname.includes("/apply/")) {
    log("SDUI apply page detected — filling directly");
    await sleep(1500);
    const container =
      document.querySelector<HTMLElement>("main") ??
      document.querySelector<HTMLElement>("[role='main']") ??
      document.body;
    await runCopilotFillLoop(container, job, true);
    return;
  }

  // Check if modal is already open (user may have clicked manually)
  let modal = activeModal ?? findOpenApplyModal();
  if (modal) { await runCopilotFillLoop(modal, job); return; }

  // Wait up to 8s for the Apply button to appear
  const applyBtn = await waitForApplyButton(8000);
  if (!applyBtn) {
    chrome.runtime.sendMessage({
      type: "COPILOT_BLOCKED",
      jobId: job.id,
      error: "Apply button not found after 8s — the job may not support Easy Apply",
      blockedFields: [],
    });
    return;
  }

  // Early external-link detection: avoid clicking an anchor that opens a new tab
  const earlyText = (applyBtn.textContent ?? "").trim().toLowerCase();
  const earlyIsAnchor = applyBtn instanceof HTMLAnchorElement || applyBtn.tagName === "A";
  const earlyHref = earlyIsAnchor ? (applyBtn as HTMLAnchorElement).href : null;
  if (
    earlyIsAnchor && earlyHref &&
    !earlyText.includes("easy apply") &&
    !earlyHref.startsWith("javascript:") &&
    earlyHref !== window.location.href
  ) {
    let finalUrl = earlyHref;
    try {
      const m = earlyHref.match(/linkedin\.com\/safety\/go\/\?url=([^&]+)/);
      if (m) finalUrl = decodeURIComponent(m[1]);
    } catch { /* use raw href */ }
    log(`External Apply link detected → handing off: ${finalUrl}`);
    chrome.runtime.sendMessage({ type: "COPILOT_OPEN_EXTERNAL", jobId: job.id, url: finalUrl });
    return;
  }

  // Click Apply button and wait for modal (up to 3 attempts)
  let attempt = 0;
  while (!modal && attempt < 3) {
    attempt++;
    applyBtn.scrollIntoView({ behavior: "smooth", block: "center" });
    await sleep(400);
    simulateClick(applyBtn);
    modal = await waitForModal(4000);
    if (!modal && attempt < 3) await sleep(800);
  }

  // CDP click fallback if simulateClick was blocked by isTrusted guard
  if (!modal) {
    const isAnchor = applyBtn instanceof HTMLAnchorElement || applyBtn.tagName === "A";
    if (!isAnchor && earlyText.includes("easy apply")) {
      log("CDP click fallback");
      applyBtn.scrollIntoView({ behavior: "smooth", block: "center" });
      await sleep(300);
      await requestCdpClick(applyBtn);
      modal = await waitForModal(5000);
    }
  }

  if (!modal) {
    const isAnchor = applyBtn instanceof HTMLAnchorElement || applyBtn.tagName === "A";
    // SDUI pushState navigation — URL watcher will resume us on /apply/
    if (earlyText.includes("easy apply") && isAnchor) {
      log("SDUI anchor clicked — URL watcher will resume");
      await chrome.storage.local.set({ copilot_sdui_job: { job } });
      return;
    }
    // External apply link
    const href = isAnchor ? (applyBtn as HTMLAnchorElement).href : null;
    if (href && !href.startsWith("javascript:") && href !== window.location.href) {
      chrome.runtime.sendMessage({ type: "COPILOT_OPEN_EXTERNAL", jobId: job.id, url: href });
      return;
    }
    chrome.runtime.sendMessage({
      type: "COPILOT_BLOCKED",
      jobId: job.id,
      error: "Easy Apply modal did not open after 3 attempts",
      blockedFields: [],
    });
    return;
  }

  await runCopilotFillLoop(modal, job);
}

/** Multi-page fill loop. Auto-advances through "Next" pages; pauses at Submit for user review. */
async function runCopilotFillLoop(
  modal: HTMLElement,
  job: CopilotJob,
  sduiMode = false,
): Promise<void> {
  const MAX_PAGES = 10;
  const allQAPairs: QAPair[] = [];

  for (let page = 0; page < MAX_PAGES; page++) {
    if (page > 0) await sleep(1200); // let LinkedIn render the next page

    if (!sduiMode && !document.contains(modal)) {
      // Modal closed unexpectedly — treat as success (may have submitted)
      saveQAPairs(allQAPairs);
      showReviewBanner(job);
      return;
    }

    const fields = extractFormFields(modal);
    const forwardBtn = findForwardButton(modal);

    if (fields.length === 0 && !forwardBtn) {
      // Review/confirmation screen — show banner and wait
      saveQAPairs(allQAPairs);
      showReviewBanner(job);
      return;
    }

    if (fields.length > 0) {
      // Fill this page's fields with AI
      let fillResult = await copilotAiFill(modal, fields, job);

      if (fillResult.blocked.length > 0) {
        // Retry once after a short delay (transient API issues)
        await sleep(2000);
        fillResult = await copilotAiFill(modal, fields, job);
      }

      allQAPairs.push(...collectFilledQAPairs(fields));

      if (fillResult.blocked.length > 0) {
        showBanner(modal,
          `⚠️ Copilot needs your help: "${fillResult.blocked[0]}"${fillResult.blocked.length > 1 ? ` +${fillResult.blocked.length - 1} more` : ""} couldn't be answered.`,
          "#d97706"
        );
        chrome.runtime.sendMessage({
          type: "COPILOT_BLOCKED",
          jobId: job.id,
          blockedFields: fillResult.blocked,
        });
        return;
      }
    }

    if (!forwardBtn) {
      saveQAPairs(allQAPairs);
      showReviewBanner(job);
      return;
    }

    const btnText = (forwardBtn.textContent ?? "").trim().toLowerCase();
    const isSubmit =
      btnText.includes("submit") || btnText === "apply" ||
      btnText.includes("send") || btnText.includes("finish") ||
      forwardBtn.getAttribute("type") === "submit";

    if (isSubmit) {
      // Final page — save Q&A pairs and show review banner (don't auto-submit)
      saveQAPairs(allQAPairs);
      showReviewBanner(job, forwardBtn);
      return;
    }

    // Intermediate page — auto-click Next
    showBanner(modal, `Copilot: filling step ${page + 2}…`, "#2563eb", 1200);
    forwardBtn.click();
  }

  chrome.runtime.sendMessage({
    type: "COPILOT_BLOCKED",
    jobId: job.id,
    error: "Exceeded maximum form pages (10)",
    blockedFields: [],
  });
}

/**
 * Fill a page of the modal with AI and return the list of blocked required fields.
 * Blocked = required field with empty AI answer and no LLM-quota excuse.
 */
async function copilotAiFill(
  _modal: HTMLElement,
  fields: FormField[],
  job: CopilotJob
): Promise<{ blocked: string[] }> {
  return new Promise((resolve) => {
    const msg: ExtensionMessage = {
      type: "APPLY_REQUEST",
      payload: {
        jobUrl: job.jobUrl,
        jobTitle: job.jobTitle,
        companyName: job.companyName,
        platform: "linkedin",
        formFields: fields.map(({ element: _el, ...rest }) => rest),
      },
    };

    const timer = setTimeout(() => resolve({ blocked: ["Request timed out — check backend"] }), 45_000);

    chrome.runtime.sendMessage(msg, (response: ExtensionMessage) => {
      clearTimeout(timer);
      if (chrome.runtime.lastError || !response) {
        resolve({ blocked: [chrome.runtime.lastError?.message ?? "Extension error"] });
        return;
      }
      if (response.type === "APPLY_ERROR") { resolve({ blocked: [response.error] }); return; }
      if (response.type === "APPLY_RESPONSE") {
        isFillingForm = true;
        const answerMap = new Map(response.payload.answers.map((a) => [a.label, a]));
        for (const field of fields) {
          const answer = answerMap.get(field.label);
          if (answer && field.element) fillField(field, answer.value as string | string[]);
        }
        isFillingForm = false;

        const blocked = response.payload.answers
          .filter((a) => {
            const field = fields.find((f) => f.label === a.label);
            if (!field?.required) return false;
            const val = a.value;
            const isEmpty = Array.isArray(val) ? val.length === 0 : !String(val).trim();
            if (!isEmpty || a.confidence > 0.1) return false;
            const reason = (a.reasoning ?? "").toLowerCase();
            return !reason.includes("quota") && !reason.includes("429") &&
              !reason.includes("retry in") && !reason.includes("skipped") &&
              !reason.includes("no llm configured");
          })
          .map((a) => a.label);

        resolve({ blocked });
      } else {
        resolve({ blocked: [] });
      }
    });
  });
}

// ─── Review banner (shown after form is filled, before user submits) ──────────

/**
 * Show the copilot review banner after filling is complete.
 * The banner contains "Mark Done" and "Skip" buttons.
 * The user manually clicks Submit on the form, then clicks "Mark Done".
 *
 * @param submitBtn  The form's Submit button (highlighted with a pulsing border).
 */
function showReviewBanner(job: CopilotJob, submitBtn?: HTMLElement | null): void {
  document.getElementById("ja-copilot-banner")?.remove();

  // Highlight the submit button so the user can find it easily
  if (submitBtn) {
    submitBtn.style.outline = "3px solid #2563eb";
    submitBtn.style.outlineOffset = "2px";
    submitBtn.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  const banner = document.createElement("div");
  banner.id = "ja-copilot-banner";
  banner.style.cssText = css([
    "position:fixed", "bottom:24px", "left:50%", "transform:translateX(-50%)",
    "z-index:2147483647", "background:#1e293b", "color:#f8fafc",
    "border-radius:12px", "padding:14px 18px", "font-size:13px",
    "box-shadow:0 4px 24px rgba(0,0,0,0.35)", "min-width:320px", "max-width:420px",
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
  ]);

  const jobLabel = [job.jobTitle, job.companyName].filter(Boolean).join(" @ ");

  banner.innerHTML = `
    <div style="display:flex;align-items:flex-start;gap:10px;">
      <span style="font-size:18px;flex-shrink:0;margin-top:1px;">🤖</span>
      <div style="flex:1;min-width:0;">
        <div style="font-weight:600;font-size:13px;color:#f8fafc;margin-bottom:3px;">
          Copilot filled the form
        </div>
        ${jobLabel ? `<div style="font-size:11px;color:#94a3b8;margin-bottom:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(jobLabel)}</div>` : ""}
        <div style="font-size:12px;color:#cbd5e1;margin-bottom:12px;">
          Review the answers, then click <strong style="color:#fff">Submit</strong> on the form.
        </div>
        <div style="display:flex;gap:8px;">
          <button id="ja-cp-done" style="flex:1;padding:8px 12px;background:#16a34a;color:#fff;border:none;border-radius:8px;font-size:12px;font-weight:600;cursor:pointer;">
            ✓ Mark as Done
          </button>
          <button id="ja-cp-skip" style="flex:1;padding:8px 12px;background:transparent;color:#94a3b8;border:1px solid #334155;border-radius:8px;font-size:12px;font-weight:500;cursor:pointer;">
            ✗ Skip
          </button>
        </div>
      </div>
    </div>
  `;

  document.body.appendChild(banner);

  document.getElementById("ja-cp-done")!.onclick = () => {
    banner.remove();
    if (submitBtn) { submitBtn.style.outline = ""; submitBtn.style.outlineOffset = ""; }
    chrome.runtime.sendMessage({ type: "COPILOT_MARK_DONE", jobId: job.id });
  };

  document.getElementById("ja-cp-skip")!.onclick = () => {
    banner.remove();
    if (submitBtn) { submitBtn.style.outline = ""; submitBtn.style.outlineOffset = ""; }
    chrome.runtime.sendMessage({ type: "COPILOT_SKIP", jobId: job.id });
  };
}

// ─── Field extraction ─────────────────────────────────────────────────────────

export function extractFormFields(modal: HTMLElement): FormField[] {
  const fields: FormField[] = [];
  const seen = new Set<Element>();

  const isReq = (el: Element) =>
    (el as HTMLInputElement).required || el.getAttribute("aria-required") === "true";

  // Text / email / tel / number / date / url (also input without explicit type)
  modal.querySelectorAll<HTMLInputElement>(
    "input[type=text], input[type=email], input[type=tel], " +
    "input[type=number], input[type=date], input[type=url], input:not([type])"
  ).forEach((el) => {
    if (seen.has(el) || el.hidden || el.type === "hidden" || !isVisible(el)) return;
    const label = getLabelFor(el, modal);
    if (!label) return;
    seen.add(el);
    const t = el.type;
    fields.push({
      label,
      fieldType: t === "date" ? "date" : t === "number" ? "number" : "text",
      options: [],
      required: isReq(el),
      element: el,
    });
  });

  // Textareas
  modal.querySelectorAll<HTMLTextAreaElement>("textarea").forEach((el) => {
    if (seen.has(el) || el.hidden || !isVisible(el)) return;
    const label = getLabelFor(el, modal);
    if (!label) return;
    seen.add(el);
    fields.push({ label, fieldType: "textarea", options: [], required: isReq(el), element: el });
  });

  // Selects
  modal.querySelectorAll<HTMLSelectElement>("select").forEach((el) => {
    if (seen.has(el) || el.hidden || !isVisible(el)) return;
    const label = getLabelFor(el, modal);
    if (!label) return;
    const options = Array.from(el.options)
      .map((o) => o.text.trim())
      .filter((t) => t && !/^(select an option|select|choose|--)/i.test(t));
    seen.add(el);
    fields.push({ label, fieldType: "dropdown", options, required: isReq(el), element: el });
  });

  // Radio groups — fieldset/legend
  const handledRadioNames = new Set<string>();
  modal.querySelectorAll<HTMLFieldSetElement>("fieldset").forEach((fs) => {
    const legend = fs.querySelector("legend");
    const label = legend?.textContent?.trim();
    if (!label) return;
    const radios = Array.from(fs.querySelectorAll<HTMLInputElement>("input[type=radio]"));
    if (!radios.length) return;
    radios.forEach((r) => { seen.add(r); if (r.name) handledRadioNames.add(r.name); });
    const options = radios.map((r) => getChoiceOptionLabel(r, fs)).filter(Boolean);
    fields.push({
      label,
      fieldType: "radio",
      options,
      required: radios.some((r) => isReq(r)),
      element: radios[0],
    });
  });

  // Radio groups — name-based fallback
  const radioGroups = new Map<string, HTMLInputElement[]>();
  modal.querySelectorAll<HTMLInputElement>("input[type=radio]").forEach((el) => {
    if (seen.has(el) || handledRadioNames.has(el.name)) return;
    const key = el.name || el.id;
    if (!key) return;
    const g = radioGroups.get(key) ?? [];
    g.push(el);
    radioGroups.set(key, g);
  });
  radioGroups.forEach((radios) => {
    const label = getLabelFor(radios[0], modal);
    if (!label) return;
    radios.forEach((r) => seen.add(r));
    const options = radios.map((r) => getChoiceOptionLabel(r, modal)).filter(Boolean);
    fields.push({
      label,
      fieldType: "radio",
      options,
      required: radios.some((r) => isReq(r)),
      element: radios[0],
    });
  });

  // Checkboxes
  const checkboxGroups = new Map<string, HTMLInputElement[]>();
  let anonIdx = 0;
  modal.querySelectorAll<HTMLInputElement>("input[type=checkbox]").forEach((el) => {
    if (seen.has(el)) return;
    const key = el.name || el.id || `__anon_cb_${anonIdx++}`;
    const g = checkboxGroups.get(key) ?? [];
    g.push(el);
    checkboxGroups.set(key, g);
  });
  checkboxGroups.forEach((checkboxes) => {
    const label = getLabelFor(checkboxes[0], modal);
    if (!label) return;
    checkboxes.forEach((c) => seen.add(c));
    const options = checkboxes.map((c) => getChoiceOptionLabel(c, modal)).filter(Boolean);
    fields.push({
      label,
      fieldType: "checkbox",
      options,
      required: checkboxes.some((c) => isReq(c)),
      element: checkboxes[0],
    });
  });

  return fields;
}

export function getLabelFor(el: Element, root: ParentNode = document): string | null {
  const id = el.getAttribute("id");
  if (id) {
    try {
      const label = root.querySelector(`label[for="${CSS.escape(id)}"]`);
      if (label?.textContent?.trim()) return label.textContent.trim();
    } catch {
      const label = root.querySelector(`label[for="${id}"]`);
      if (label?.textContent?.trim()) return label.textContent.trim();
    }
  }

  const ariaLabel = el.getAttribute("aria-label");
  if (ariaLabel?.trim()) return ariaLabel.trim();

  const labelledBy = el.getAttribute("aria-labelledby");
  if (labelledBy) {
    const text = labelledBy.split(" ")
      .map((ref) => document.getElementById(ref)?.textContent?.trim())
      .filter(Boolean).join(" ");
    if (text) return text;
  }

  const wrapping = el.closest("label");
  if (wrapping) {
    const clone = wrapping.cloneNode(true) as HTMLElement;
    clone.querySelectorAll("input,select,textarea,button").forEach((n) => n.remove());
    const text = clone.textContent?.trim();
    if (text) return text;
  }

  // LinkedIn-specific container patterns
  const container = el.closest(
    "[data-test-form-element], .fb-dash-form-element, " +
    ".jobs-easy-apply-form-element, .artdeco-text-input, " +
    "[class*='form-element'], [class*='field-wrapper'], [class*='form-group']"
  );
  if (container) {
    const labelEl = container.querySelector(
      "label, legend, [data-test-form-element-label], [class*='label']"
    );
    if (labelEl?.textContent?.trim()) return labelEl.textContent.trim();
  }

  return null;
}

// ─── Error banner ─────────────────────────────────────────────────────────────

function parseError(raw: string): string {
  const s = raw.toLowerCase();
  const retryMatch = raw.match(/retry[_\s]*delay\s*\{?\s*seconds\s*[=:]\s*(\d+)/i)
    ?? raw.match(/please retry in\s+([\d.]+)s/i)
    ?? raw.match(/retry after\s+(\d+)/i);
  const retryHint = retryMatch ? ` Retry in ${Math.ceil(parseFloat(retryMatch[1]))}s.` : "";

  if (s.includes("429") || s.includes("quota") || s.includes("rate limit") || s.includes("resource_exhausted")) {
    const clean = raw
      .replace(/\[[\s\S]*?\]/g, "")
      .replace(/violations\s*\{[\s\S]*?\}/g, "")
      .replace(/^(backend error \(\d+\):\s*)/i, "")
      .replace(/^(agent error:\s*)/i, "")
      .split("\n")[0].trim();
    return `429: ${clean.split(/[.!]/)[0].trim().slice(0, 120) || "API quota exceeded"}.${retryHint}`;
  }
  if (s.includes("401") || s.includes("unauthenticated")) return "401: Invalid API key — check Settings.";
  if (s.includes("econnrefused") || s.includes("failed to fetch")) return "Cannot reach backend — is it running?";
  const first = raw.replace(/^(agent error:\s*|backend error[^:]*:\s*)/i, "").split("\n")[0].trim();
  return first.length > 150 ? first.slice(0, 147) + "…" : first;
}

function showErrorBanner(modal: HTMLElement, message: string) {
  document.getElementById("ja-error-banner")?.remove();
  const banner = document.createElement("div");
  banner.id = "ja-error-banner";
  banner.style.cssText =
    "background:#fee2e2;color:#991b1b;padding:8px 12px;border-radius:6px;" +
    "margin:8px;font-size:12px;position:relative;z-index:9998;cursor:pointer;";
  banner.textContent = parseError(message);
  banner.onclick = () => banner.remove();
  modal.prepend(banner);
  setTimeout(() => banner.remove(), 7000);
}

function showBanner(container: HTMLElement, text: string, color: string, autoDismissMs = 0): void {
  const id = "ja-copilot-step-banner";
  document.getElementById(id)?.remove();
  const el = document.createElement("div");
  el.id = id;
  el.textContent = text;
  el.style.cssText =
    `position:sticky;bottom:0;background:${color};color:#fff;` +
    "padding:7px 14px;font-size:12px;z-index:9999;text-align:center;" +
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;";
  container.append(el);
  if (autoDismissMs > 0) setTimeout(() => el.remove(), autoDismissMs);
}

// ─── Page metadata ────────────────────────────────────────────────────────────

function getJobTitle(): string | undefined {
  return (
    document.querySelector(
      "h1.t-24, .job-details-jobs-unified-top-card__job-title h1, " +
      ".jobs-unified-top-card__job-title h1"
    )?.textContent?.trim() ?? document.querySelector("h1")?.textContent?.trim()
  );
}

function getCompanyName(): string | undefined {
  return (
    document.querySelector(
      ".job-details-jobs-unified-top-card__company-name a, " +
      ".jobs-unified-top-card__company-name a"
    )?.textContent?.trim()
  );
}

// ─── Apply button finder ──────────────────────────────────────────────────────

function findApplyButton(): HTMLElement | null {
  const buttons = Array.from(document.querySelectorAll<HTMLButtonElement>("button"));
  const links   = Array.from(document.querySelectorAll<HTMLAnchorElement>("a[aria-label], a[href*='/apply']"));
  const roles   = Array.from(document.querySelectorAll<HTMLElement>('[role="button"]'));
  const all = [...buttons, ...links, ...roles];
  const t = (el: HTMLElement) =>
    ((el as HTMLButtonElement).innerText || el.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();

  // 1. aria-label contains "easy apply"
  for (const el of all) {
    if ((el.getAttribute("aria-label") ?? "").toLowerCase().includes("easy apply")) return el;
  }
  // 2. Text "easy apply"
  for (const el of all) { if (t(el).includes("easy apply")) return el; }
  // 3. LinkedIn data attributes
  const byAttr = document.querySelector<HTMLButtonElement>(
    "[data-control-name='jobdetails_topcard_inapply'], .jobs-apply-button, " +
    ".jobs-s-apply button, [data-test='easy-apply-button']"
  );
  if (byAttr) return byAttr;
  // 4. Primary button in known job-detail containers
  for (const sel of [
    ".jobs-details__main-content", ".job-view-layout", ".jobs-unified-top-card",
    ".job-details-jobs-unified-top-card", ".jobs-details", "main",
  ]) {
    const card = document.querySelector(sel);
    if (!card) continue;
    for (const btn of Array.from(card.querySelectorAll<HTMLElement>(
      "button.artdeco-button--primary, button[type='button'], [role='button']"
    ))) {
      if (t(btn).includes("apply")) return btn;
    }
  }
  // 5. Any visible apply button
  for (const el of Array.from(document.querySelectorAll<HTMLElement>("button, a, [role='button']"))) {
    const txt = t(el);
    if ((txt === "apply" || txt === "apply now" || txt.includes("easy apply")) && isVisible(el)) return el;
  }
  return null;
}

async function waitForApplyButton(timeoutMs: number): Promise<HTMLElement | null> {
  const deadline = Date.now() + timeoutMs;
  let scrolled = false;
  while (Date.now() < deadline) {
    const btn = findApplyButton();
    if (btn) { btn.scrollIntoView({ behavior: "smooth", block: "center" }); await sleep(300); return btn; }
    if (!scrolled && Date.now() - (deadline - timeoutMs) > 3000) {
      window.scrollTo({ top: 400, behavior: "smooth" });
      await sleep(500);
      window.scrollTo({ top: 0, behavior: "smooth" });
      await sleep(500);
      scrolled = true;
    }
    await sleep(500);
  }
  return null;
}

async function waitForModal(timeoutMs: number): Promise<HTMLElement | null> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const m = findOpenApplyModal();
    if (m) return m;
    await sleep(300);
  }
  return null;
}

// ─── Q&A save ─────────────────────────────────────────────────────────────────

function saveQAPairs(pairs: QAPair[]): void {
  if (!pairs.length) return;
  const seen = new Set<string>();
  const unique = pairs.filter((p) => {
    if (seen.has(p.question)) return false;
    seen.add(p.question);
    return true;
  });
  chrome.runtime.sendMessage({ type: "LEARN_QA", pairs: unique });
}

// ─── CDP real click relay ─────────────────────────────────────────────────────

async function requestCdpClick(el: HTMLElement): Promise<void> {
  const rect = el.getBoundingClientRect();
  await new Promise<void>((resolve) => {
    chrome.runtime.sendMessage(
      { type: "CDP_CLICK_APPLY", x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 },
      () => resolve()
    );
  });
}

// ─── Simulate realistic click ──────────────────────────────────────────────────

function simulateClick(el: HTMLElement): void {
  const opts: MouseEventInit = { bubbles: true, cancelable: true, view: window };
  el.focus({ preventScroll: true });
  el.dispatchEvent(new PointerEvent("pointerover",  { ...opts, isPrimary: true }));
  el.dispatchEvent(new PointerEvent("pointerenter", { ...opts, isPrimary: true, bubbles: false }));
  el.dispatchEvent(new MouseEvent("mouseover", opts));
  el.dispatchEvent(new PointerEvent("pointermove",  { ...opts, isPrimary: true }));
  el.dispatchEvent(new MouseEvent("mousemove", opts));
  el.dispatchEvent(new PointerEvent("pointerdown",  { ...opts, isPrimary: true }));
  el.dispatchEvent(new MouseEvent("mousedown", opts));
  el.dispatchEvent(new PointerEvent("pointerup",    { ...opts, isPrimary: true }));
  el.dispatchEvent(new MouseEvent("mouseup", opts));
  el.dispatchEvent(new MouseEvent("click", opts));
  el.click();
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

function isVisible(el: HTMLElement): boolean {
  if (!el.isConnected) return false;
  const s = window.getComputedStyle(el);
  return s.display !== "none" && s.visibility !== "hidden" && s.opacity !== "0";
}

function css(rules: string[]): string { return rules.join(";"); }
function log(msg: string): void { console.log(`[Job Applier Copilot] ${msg}`); }
function sleep(ms: number): Promise<void> { return new Promise((r) => setTimeout(r, ms)); }

// ─── Guard against double-init (service worker may re-inject on fallback) ─────

// `typeof chrome` guard: lets unit tests import the exported helpers under
// jsdom (no chrome global) without running the content-script bootstrap.
if (
  typeof chrome !== "undefined" &&
  chrome.runtime &&
  !(window as unknown as Record<string, boolean>).__jaLinkedInLoaded
) {
  (window as unknown as Record<string, boolean>).__jaLinkedInLoaded = true;
  init();
}
