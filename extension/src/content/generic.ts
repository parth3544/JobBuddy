/**
 * Generic Job Application Form Handler — Copilot Mode
 *
 * Supported platforms: Greenhouse, Lever, Workday, Indeed, SmartRecruiters,
 * Jobvite, iCIMS, Taleo, Google Forms, Internshala, and any standard HTML form.
 *
 * MANUAL COPILOT (user clicks "AI Fill"):
 *   Detects form fields → calls backend AI → fills fields → shows review overlay.
 *
 * AUTO COPILOT (COPILOT_FILL from service worker):
 *   Same fill flow, but initiated by the service worker when this tab was opened
 *   for a queued job. After filling, shows a review banner with "Mark Done" / "Skip"
 *   instead of auto-submitting. User reviews, submits manually, then clicks "Mark Done".
 */

import type { FormField, ExtensionMessage, Platform, CopilotJob, QAPair } from "../types";
import {
  fillForm,
  fillField,
  findForwardButton,
  collectFilledQAPairs,
  cssEscape,
  getChoiceOptionLabel,
  escapeHtml,
} from "./form-filler";

const FILL_BTN_ID = "ja-fill-btn";

let isFillingForm = false;
let initDone = false;

// ─── Platform detection ───────────────────────────────────────────────────────

function detectPlatform(): Platform {
  const host = window.location.hostname.toLowerCase();
  if (host.includes("greenhouse.io"))   return "greenhouse";
  if (host.includes("lever.co"))        return "lever";
  if (host.includes("myworkday.com") || host.includes("workday.com")) return "workday";
  if (host.includes("indeed.com"))      return "indeed";
  if (host.includes("smartrecruiters.com")) return "smartrecruiters";
  if (host.includes("jobvite.com"))     return "jobvite";
  if (host.includes("icims.com"))       return "icims";
  if (host.includes("taleo.net"))       return "taleo";
  if (host.includes("docs.google.com") && window.location.pathname.startsWith("/forms")) return "google_forms";
  if (host.includes("internshala.com")) return "internshala";
  return "generic";
}

function isGoogleForms(): boolean { return detectPlatform() === "google_forms"; }
function isInternshala(): boolean { return detectPlatform() === "internshala"; }

// ─── Internshala form extraction ──────────────────────────────────────────────

function getInternshalaContainer(): HTMLElement | null {
  const el = document.querySelector<HTMLElement>("#application-form-container");
  if (!el) return null;
  return window.getComputedStyle(el).display !== "none" ? el : null;
}

export function extractInternshalaFields(container: HTMLElement): FormField[] {
  const fields: FormField[] = [];
  const seen = new Set<Element>();

  // Confirm availability radio group
  const availHeading = container.querySelector<HTMLElement>(
    "#confirm_availability_container .question-heading"
  );
  const availLabel = availHeading?.textContent?.trim() ?? "Confirm your availability";
  const availRadios = Array.from(
    container.querySelectorAll<HTMLInputElement>("input[name='confirm_availability']")
  );
  if (availRadios.length) {
    availRadios.forEach((r) => seen.add(r));
    const options = availRadios.map((r) => {
      const lbl = container.querySelector<HTMLElement>(`label[for="${CSS.escape(r.id)}"]`);
      return lbl?.textContent?.trim().replace(/\s+/g, " ") ?? r.value;
    }).filter(Boolean) as string[];
    fields.push({ label: availLabel, fieldType: "radio", options, required: true, element: availRadios[0] });
  }

  const availTextarea = container.querySelector<HTMLTextAreaElement>(
    "textarea[name='confirm_availability_textarea']"
  );
  if (availTextarea && !seen.has(availTextarea)) {
    seen.add(availTextarea);
    fields.push({ label: "Availability details", fieldType: "textarea", options: [], required: false, element: availTextarea });
  }

  // Additional/custom questions
  container.querySelectorAll<HTMLElement>(".form-group.additional_question").forEach((group) => {
    const qLabel = group.querySelector<HTMLElement>(".assessment_question label, .assessment_question");
    const labelText = qLabel?.textContent?.trim().replace(/\s+/g, " ") ?? "";
    if (!labelText) return;

    const textarea = group.querySelector<HTMLTextAreaElement>("textarea[name^='custom_question_text_']");
    if (textarea && !seen.has(textarea)) {
      seen.add(textarea);
      fields.push({
        label: labelText, fieldType: "textarea", options: [],
        required: textarea.required || textarea.getAttribute("aria-required") === "true",
        element: textarea,
      });
      return;
    }

    const radios = Array.from(
      group.querySelectorAll<HTMLInputElement>("input[name^='custom_question_radio_']")
    );
    if (radios.length && !seen.has(radios[0])) {
      radios.forEach((r) => seen.add(r));
      const options = radios.map((r) => {
        const lbl = group.querySelector<HTMLElement>(`label[for="${CSS.escape(r.id)}"]`);
        return lbl?.textContent?.trim() ?? r.value;
      }).filter(Boolean) as string[];
      fields.push({
        label: labelText, fieldType: "radio", options,
        required: radios[0].getAttribute("aria-required") === "true",
        element: radios[0],
      });
    }
  });

  // Cover letter
  const coverLetter = container.querySelector<HTMLTextAreaElement>(
    "textarea[name='cover_letter'], textarea#cover_letter"
  );
  if (coverLetter && isVisible(coverLetter) && !seen.has(coverLetter)) {
    seen.add(coverLetter);
    const lbl = container.querySelector<HTMLElement>(".cover-letter-heading, .cover_letter_heading")
      ?.textContent?.trim() ?? "Cover letter";
    fields.push({ label: lbl, fieldType: "textarea", options: [], required: false, element: coverLetter });
  }

  return fields;
}

// ─── Visibility & Shadow DOM helpers ──────────────────────────────────────────

function isVisible(el: HTMLElement): boolean {
  const s = window.getComputedStyle(el);
  if (s.display === "none" || s.visibility === "hidden" || s.opacity === "0") return false;
  // In jsdom offsetWidth/offsetHeight are 0 for all elements; only enforce layout box in real browsers
  if (el.getClientRects().length > 0) return el.offsetWidth > 0 && el.offsetHeight > 0;
  return !el.hidden;
}

/** Query `selector` across `root` and any open Shadow DOM subtrees. */
function queryAllDeep<T extends Element>(root: ParentNode, selector: string): T[] {
  const out: T[] = Array.from(root.querySelectorAll<T>(selector));
  const all = root.querySelectorAll<HTMLElement>("*");
  for (const host of Array.from(all)) {
    if (host.shadowRoot) {
      out.push(...queryAllDeep<T>(host.shadowRoot, selector));
    }
  }
  return out;
}

function isFieldRequired(el: Element, rawLabel?: string | null): boolean {
  if ((el as HTMLInputElement).required) return true;
  if (el.getAttribute("aria-required") === "true") return true;
  if (rawLabel && /\*\s*$/.test(rawLabel.trim())) return true;
  const group = el.closest("fieldset, [role='listitem'], [data-params], [class*='form-group'], [class*='field']");
  if (group?.querySelector("[aria-label*='required' i], .required-asterisk")) return true;
  return false;
}

// ─── Label resolution (6-strategy cascade) ────────────────────────────────────

function cleanLabel(text: string): string {
  return text
    .replace(/\s*\*\s*$/, "")
    .replace(/\s*\(required\)\s*$/i, "")
    .replace(/\bRequired\b/g, "")
    .trim();
}

export function getLabelFor(
  el: Element,
  root: Document | HTMLElement = document
): string | null {
  const rootNode = el.getRootNode();
  const searchRoots: Array<ParentNode> =
    rootNode instanceof ShadowRoot ? [rootNode, root] : [root];

  const id = el.getAttribute("id");
  if (id) {
    for (const r of searchRoots) {
      try {
        const lbl = r.querySelector(`label[for="${CSS.escape(id)}"]`);
        if (lbl?.textContent?.trim()) return cleanLabel(lbl.textContent.trim());
      } catch {
        const lbl = r.querySelector(`label[for="${id}"]`);
        if (lbl?.textContent?.trim()) return cleanLabel(lbl.textContent.trim());
      }
    }
  }

  const aria = el.getAttribute("aria-label");
  if (aria?.trim()) return cleanLabel(aria.trim());

  const labelledBy = el.getAttribute("aria-labelledby");
  if (labelledBy) {
    const text = labelledBy.split(" ")
      .map((ref) => {
        for (const r of searchRoots) {
          const found = (r as Document | ShadowRoot).getElementById?.(ref) ?? r.querySelector(`#${cssEscape(ref)}`);
          if (found?.textContent?.trim()) return found.textContent.trim();
        }
        return document.getElementById(ref)?.textContent?.trim();
      })
      .filter(Boolean).join(" ");
    if (text) return cleanLabel(text);
  }

  const wrapping = el.closest("label");
  if (wrapping) {
    const clone = wrapping.cloneNode(true) as HTMLElement;
    clone.querySelectorAll("input,select,textarea,button,span[aria-hidden]").forEach((n) => n.remove());
    const text = clone.textContent?.trim();
    if (text) return cleanLabel(text);
  }

  let walker: Element | null = el.parentElement;
  for (let depth = 0; depth < 5; depth++) {
    if (!walker) break;
    const labelEl = walker.querySelector<HTMLElement>(
      "label, legend, [class*='label' i], [class*='Label'], " +
      "[data-label], [class*='title' i], [class*='heading' i]"
    );
    if (labelEl && !labelEl.contains(el)) {
      const text = labelEl.textContent?.trim();
      if (text && text.length < 120 && text.length > 1) return cleanLabel(text);
    }
    const prev = walker.previousElementSibling;
    if (prev && !prev.querySelector("input,select,textarea")) {
      const text = prev.textContent?.trim();
      if (text && text.length < 120 && text.length > 1) return cleanLabel(text);
    }
    walker = walker.parentElement;
  }

  const ph = (el as HTMLInputElement).placeholder;
  if (ph?.trim()) return ph.trim();

  return null;
}

// ─── Form field extraction ────────────────────────────────────────────────────

export function extractFormFields(container: HTMLElement = document.body): FormField[] {
  const fields: FormField[] = [];
  const seen = new Set<Element>();

  // Radio groups — fieldset/legend
  queryAllDeep<HTMLFieldSetElement>(container, "fieldset").forEach((fs) => {
    const legend = fs.querySelector("legend");
    const rawLegend = legend?.textContent?.trim() ?? "";
    const label = rawLegend ? cleanLabel(rawLegend) : "";
    if (!label) return;
    const radios = Array.from(fs.querySelectorAll<HTMLInputElement>("input[type=radio]"));
    if (!radios.length) return;
    radios.forEach((r) => seen.add(r));
    const options = radios
      .map((r) => getChoiceOptionLabel(r, fs))
      .filter(Boolean);
    fields.push({
      label,
      fieldType: "radio",
      options,
      required: radios.some((r) => isFieldRequired(r, rawLegend)),
      element: radios[0],
    });
  });

  // Radio groups — name-based fallback
  const radioGroups = new Map<string, HTMLInputElement[]>();
  queryAllDeep<HTMLInputElement>(container, "input[type=radio]").forEach((el) => {
    if (seen.has(el)) return;
    const key = el.name || el.id;
    if (!key) return;
    const g = radioGroups.get(key) ?? [];
    g.push(el);
    radioGroups.set(key, g);
  });
  radioGroups.forEach((radios) => {
    const label = getLabelFor(radios[0], container);
    if (!label) return;
    radios.forEach((r) => seen.add(r));
    const options = radios
      .map((r) => getChoiceOptionLabel(r, container))
      .filter(Boolean);
    fields.push({
      label,
      fieldType: "radio",
      options,
      required: radios.some((r) => isFieldRequired(r)),
      element: radios[0],
    });
  });

  // Checkbox groups (including standalone unnamed checkboxes)
  const checkboxGroups = new Map<string, HTMLInputElement[]>();
  let anonCbIndex = 0;
  queryAllDeep<HTMLInputElement>(container, "input[type=checkbox]").forEach((el) => {
    if (seen.has(el)) return;
    const key = el.name || el.id || `__anon_cb_${anonCbIndex++}`;
    const g = checkboxGroups.get(key) ?? [];
    g.push(el);
    checkboxGroups.set(key, g);
  });
  checkboxGroups.forEach((checkboxes) => {
    const label = getLabelFor(checkboxes[0], container);
    if (!label) return;
    checkboxes.forEach((c) => seen.add(c));
    const options = checkboxes
      .map((c) => getChoiceOptionLabel(c, container))
      .filter(Boolean);
    fields.push({
      label,
      fieldType: "checkbox",
      options,
      required: checkboxes.some((c) => isFieldRequired(c)),
      element: checkboxes[0],
    });
  });

  // Text-like inputs
  queryAllDeep<HTMLInputElement>(
    container,
    "input[type=text], input[type=email], input[type=tel], " +
    "input[type=number], input[type=date], input[type=url], input:not([type])"
  ).forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    const label = getLabelFor(el, container);
    if (!label) return;
    seen.add(el);
    const t = el.type;
    fields.push({
      label,
      fieldType: t === "date" ? "date" : t === "number" ? "number" : "text",
      options: [],
      required: isFieldRequired(el),
      element: el,
    });
  });

  // Textareas
  queryAllDeep<HTMLTextAreaElement>(container, "textarea").forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    const label = getLabelFor(el, container);
    if (!label) return;
    seen.add(el);
    fields.push({
      label,
      fieldType: "textarea",
      options: [],
      required: isFieldRequired(el),
      element: el,
    });
  });

  // Contenteditable rich-text fields
  queryAllDeep<HTMLElement>(container, '[contenteditable="true"]').forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    if (el.closest("input, textarea, select")) return;
    const label = getLabelFor(el, container);
    if (!label) return;
    seen.add(el);
    fields.push({
      label,
      fieldType: "textarea",
      options: [],
      required: isFieldRequired(el),
      element: el,
    });
  });

  // Selects
  queryAllDeep<HTMLSelectElement>(container, "select").forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    const label = getLabelFor(el, container);
    if (!label) return;
    const options = Array.from(el.options)
      .map((o) => o.text.trim())
      .filter((t) => t && !/^(select|choose|pick|--)/i.test(t));
    seen.add(el);
    fields.push({
      label,
      fieldType: "dropdown",
      options,
      required: isFieldRequired(el),
      element: el,
    });
  });

  // Custom ARIA listboxes not already backed by a native select/input
  queryAllDeep<HTMLElement>(container, '[role="listbox"]').forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    if (el.closest("select")) return;
    const label = getLabelFor(el, container);
    if (!label) return;
    const options = Array.from(el.querySelectorAll<HTMLElement>('[role="option"]'))
      .map((o) => (o.getAttribute("data-value") || o.textContent || "").replace(/\s+/g, " ").trim())
      .filter((t) => t && !/^(select|choose|pick|--)/i.test(t));
    seen.add(el);
    fields.push({
      label,
      fieldType: "dropdown",
      options,
      required: isFieldRequired(el),
      element: el,
    });
  });

  return fields;
}

// ─── Google Forms extraction ──────────────────────────────────────────────────

function getAriaLabelText(el: HTMLElement): string | null {
  const direct = el.getAttribute("aria-label");
  if (direct?.trim()) return cleanLabel(direct.trim());
  const ids = el.getAttribute("aria-labelledby");
  if (ids) {
    const text = ids.split(" ")
      .map((id) => document.getElementById(id)?.textContent?.trim())
      .filter(Boolean).join(" ");
    if (text) return cleanLabel(text);
  }
  const item = el.closest<HTMLElement>('[role="listitem"], [data-params]');
  if (item) {
    const heading = item.querySelector<HTMLElement>('[role="heading"], [class*="title" i], [class*="heading" i]');
    const raw = heading?.textContent?.replace(/\s+/g, " ").trim();
    if (raw) return cleanLabel(raw);
  }
  return null;
}

function isGoogleQuestionRequired(el: HTMLElement): boolean {
  if (el.getAttribute("aria-required") === "true" || (el as HTMLInputElement).required) return true;
  const item = el.closest<HTMLElement>('[role="listitem"], [data-params]');
  if (!item) return false;
  if (item.querySelector('[aria-label*="Required" i], [aria-label*="required" i]')) return true;
  const heading = item.querySelector<HTMLElement>('[role="heading"]');
  if (heading && /\*\s*$/.test(heading.textContent?.trim() ?? "")) return true;
  return false;
}

export function extractGoogleFormFields(): FormField[] {
  const fields: FormField[] = [];
  const seen = new Set<Element>();

  document.querySelectorAll<HTMLElement>('[role="radiogroup"]').forEach((group) => {
    const label = getAriaLabelText(group);
    if (!label) return;
    const options: string[] = [];
    group.querySelectorAll<HTMLElement>('[role="radio"]').forEach((r) => {
      const text = (r.getAttribute("data-value") || r.getAttribute("aria-label") || r.textContent || "")
        .replace(/\s+/g, " ").trim();
      if (text) options.push(text);
    });
    const first = group.querySelector<HTMLElement>('[role="radio"]');
    if (first && options.length) {
      seen.add(group);
      fields.push({
        label,
        fieldType: "radio",
        options,
        required: isGoogleQuestionRequired(group),
        element: first,
      });
    }
  });

  document.querySelectorAll<HTMLElement>('[role="group"]').forEach((group) => {
    const checkboxes = group.querySelectorAll<HTMLElement>('[role="checkbox"]');
    if (!checkboxes.length) return;
    const label = getAriaLabelText(group);
    if (!label) return;
    const options: string[] = [];
    checkboxes.forEach((c) => {
      const text = (c.getAttribute("data-value") || c.getAttribute("aria-label") || c.textContent || "")
        .replace(/\s+/g, " ").trim();
      if (text) options.push(text);
    });
    if (options.length) {
      seen.add(group);
      fields.push({
        label,
        fieldType: "checkbox",
        options,
        required: isGoogleQuestionRequired(group),
        element: checkboxes[0],
      });
    }
  });

  // Google Forms custom dropdowns ([role="listbox"])
  document.querySelectorAll<HTMLElement>('[role="listbox"]').forEach((box) => {
    if (!isVisible(box) || seen.has(box)) return;
    const label = getAriaLabelText(box);
    if (!label) return;
    const options = Array.from(box.querySelectorAll<HTMLElement>('[role="option"]'))
      .map((o) => (o.getAttribute("data-value") || o.textContent || "").replace(/\s+/g, " ").trim())
      .filter((t) => t && !/^(choose|select|pick)/i.test(t));
    seen.add(box);
    fields.push({
      label,
      fieldType: "dropdown",
      options,
      required: isGoogleQuestionRequired(box),
      element: box,
    });
  });

  document.querySelectorAll<HTMLInputElement>(
    'input[type="text"], input[type="email"], input[type="number"], ' +
    'input[type="date"], input[type="url"], input:not([type])'
  ).forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    const label = getAriaLabelText(el) ?? getLabelFor(el);
    if (!label) return;
    seen.add(el);
    const t = el.type;
    fields.push({
      label,
      fieldType: t === "date" ? "date" : t === "number" ? "number" : "text",
      options: [],
      required: isGoogleQuestionRequired(el),
      element: el,
    });
  });

  document.querySelectorAll<HTMLTextAreaElement>("textarea").forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    const label = getAriaLabelText(el) ?? getLabelFor(el);
    if (!label) return;
    seen.add(el);
    fields.push({
      label,
      fieldType: "textarea",
      options: [],
      required: isGoogleQuestionRequired(el),
      element: el,
    });
  });

  document.querySelectorAll<HTMLSelectElement>("select").forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    const label = getAriaLabelText(el) ?? getLabelFor(el);
    if (!label) return;
    const options = Array.from(el.options)
      .map((o) => o.text.trim())
      .filter((t) => t && !/^(choose|select|pick)/i.test(t));
    seen.add(el);
    fields.push({
      label,
      fieldType: "dropdown",
      options,
      required: isGoogleQuestionRequired(el),
      element: el,
    });
  });

  return fields;
}

// ─── Floating "AI Fill" button ────────────────────────────────────────────────

function injectFillButton(container: HTMLElement): HTMLButtonElement {
  document.getElementById(FILL_BTN_ID)?.remove();

  const btn = document.createElement("button");
  btn.id = FILL_BTN_ID;
  btn.textContent = "AI Fill";
  btn.setAttribute("aria-label", "Fill form with AI");
  btn.style.cssText = [
    "position:fixed", "bottom:80px", "right:24px", "z-index:2147483647",
    "background:#2563eb", "color:#fff", "border:none", "border-radius:20px",
    "padding:8px 18px", "font-size:13px", "font-weight:600", "cursor:pointer",
    "box-shadow:0 2px 10px rgba(0,0,0,0.25)", "transition:background 0.15s",
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
  ].join(";");
  btn.onmouseenter = () => (btn.style.background = "#1d4ed8");
  btn.onmouseleave = () => (btn.style.background = "#2563eb");
  btn.onclick = () => handleManualFillRequest(container, btn);
  document.body.appendChild(btn);
  return btn;
}

// ─── Manual fill handler ──────────────────────────────────────────────────────

function parseError(raw: string): string {
  const s = raw.toLowerCase();
  const retryMatch = raw.match(/retry[_\s]*delay\s*\{?\s*seconds\s*[=:]\s*(\d+)/i)
    ?? raw.match(/please retry in\s+([\d.]+)s/i)
    ?? raw.match(/retry after\s+(\d+)/i);
  const retryHint = retryMatch ? ` Retry in ${Math.ceil(parseFloat(retryMatch[1]))}s.` : "";

  if (s.includes("429") || s.includes("quota") || s.includes("rate limit") || s.includes("resource_exhausted")) {
    const clean = raw
      .replace(/\[[\s\S]*?\]/g, "").replace(/violations\s*\{[\s\S]*?\}/g, "")
      .replace(/^(backend error \(\d+\):\s*)/i, "").replace(/^(agent error:\s*)/i, "")
      .split("\n")[0].trim();
    return `429: ${clean.split(/[.!]/)[0].trim().slice(0, 120) || "API quota exceeded"}.${retryHint}`;
  }
  if (s.includes("401") || s.includes("unauthenticated")) return "401: Invalid API key — check Settings.";
  if (s.includes("econnrefused") || s.includes("failed to fetch")) return "Cannot reach backend — is it running?";
  const first = raw.replace(/^(agent error:\s*|backend error[^:]*:\s*)/i, "").split("\n")[0].trim();
  return first.length > 150 ? first.slice(0, 147) + "…" : first;
}

async function handleManualFillRequest(container: HTMLElement, btn: HTMLButtonElement) {
  if (isFillingForm) return;

  btn.textContent = "Checking…";
  btn.disabled = true;

  const statusMsg = await new Promise<ExtensionMessage>((resolve) => {
    chrome.runtime.sendMessage({ type: "CHECK_LLM_STATUS" }, resolve);
  });

  if (statusMsg.type === "LLM_STATUS" && !statusMsg.configured) {
    showErrorToast(statusMsg.hint ?? "Add an LLM API key in Settings to use AI Fill.");
    btn.textContent = "AI Fill";
    btn.disabled = false;
    return;
  }

  isFillingForm = true;
  btn.textContent = `Filling…`;

  const fields = isGoogleForms()
    ? extractGoogleFormFields()
    : isInternshala()
    ? extractInternshalaFields(container)
    : extractFormFields(container);

  if (fields.length === 0) {
    btn.textContent = "No fillable fields";
    setTimeout(() => { btn.textContent = "AI Fill"; btn.disabled = false; }, 2500);
    isFillingForm = false;
    return;
  }

  const msg: ExtensionMessage = {
    type: "APPLY_REQUEST",
    payload: {
      jobUrl: window.location.href,
      jobTitle: getJobTitle(),
      companyName: getCompanyName(),
      platform: detectPlatform(),
      formFields: fields.map(({ element: _el, ...rest }) => rest),
    },
  };

  const timeout = setTimeout(() => {
    if (!document.body.contains(btn)) return;
    btn.remove();
    showErrorToast("Request timed out — backend may be slow or not running.");
    isFillingForm = false;
  }, 45_000);

  chrome.runtime.sendMessage(msg, (response: ExtensionMessage) => {
    clearTimeout(timeout);
    if (chrome.runtime.lastError) {
      showErrorToast(chrome.runtime.lastError.message ?? "Extension error");
      btn.textContent = "Error — Retry";
      btn.disabled = false;
      isFillingForm = false;
      return;
    }
    if (response?.type === "APPLY_RESPONSE") {
      isFillingForm = true;
      fillForm(container, fields, response.payload);
      isFillingForm = false;
      btn.remove();
    } else if (response?.type === "APPLY_ERROR") {
      showErrorToast(parseError(response.error));
      btn.textContent = "Error — Retry";
      btn.disabled = false;
      isFillingForm = false;
    } else {
      isFillingForm = false;
    }
  });
}

// ─── Copilot fill flow (triggered by service worker) ─────────────────────────

if (
  !(window as unknown as Record<string, boolean>).__jaGenericCopilotListener &&
  typeof chrome !== "undefined" &&
  chrome.runtime?.onMessage
) {
  (window as unknown as Record<string, boolean>).__jaGenericCopilotListener = true;

  chrome.runtime.onMessage.addListener(
    (message: ExtensionMessage, _sender, sendResponse) => {
      if (message.type !== "COPILOT_FILL") return;
      runCopilotFill(message.job)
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
      return true;
    }
  );
}

function getCurrentPageFields(container: HTMLElement): FormField[] {
  if (isInternshala()) return extractInternshalaFields(container);
  if (isGoogleForms()) return extractGoogleFormFields();
  return extractFormFields(container);
}

function resolveForwardButton(container: HTMLElement): HTMLElement | null {
  if (isInternshala()) {
    const internBtn = container.querySelector<HTMLElement>(
      "input#submit[type='submit'], .easy_apply_footer input[type='submit']"
    );
    if (internBtn) return internBtn;
  }
  return (
    findForwardButton(container) ??
    container.querySelector<HTMLElement>("button[type=submit], input[type=submit]")
  );
}

/** True when a button advances to another form step rather than final submission. */
export function isIntermediateStepButton(btn: HTMLElement): boolean {
  const raw = btn instanceof HTMLInputElement ? btn.value : btn.textContent;
  const text = (raw ?? "").replace(/\s+/g, " ").trim().toLowerCase();
  if (!text) return false;
  if (
    text.includes("submit") ||
    text === "apply" ||
    text.includes("send") ||
    text.includes("finish") ||
    text.includes("complete application")
  ) {
    return false;
  }
  return (
    text === "next" ||
    text.startsWith("next ") ||
    text === "continue" ||
    text.startsWith("continue ") ||
    text === "review" ||
    text === "save & continue" ||
    text === "save and continue" ||
    text === "proceed"
  );
}

function saveLearnedQAPairs(pairs: QAPair[]): void {
  if (pairs.length > 0 && typeof chrome !== "undefined" && chrome.runtime?.sendMessage) {
    chrome.runtime.sendMessage({ type: "LEARN_QA", pairs });
  }
}

async function runCopilotFill(job: CopilotJob): Promise<void> {
  let container = getFormContainer();

  // Internshala: click Easy Apply if the modal isn't open yet
  if (isInternshala() && !getInternshalaContainer()) {
    const applyBtn = findPlatformApplyButton();
    if (applyBtn) {
      applyBtn.scrollIntoView({ behavior: "smooth", block: "center" });
      await sleep(400);
      applyBtn.click();
      const deadline = Date.now() + 8000;
      while (Date.now() < deadline) {
        if (getInternshalaContainer()) break;
        await sleep(300);
      }
      container = getFormContainer();
    }
  }

  const MAX_PAGES = 8;
  const allQAPairs: QAPair[] = [];

  for (let page = 0; page < MAX_PAGES; page++) {
    container = getFormContainer();
    let fields = getCurrentPageFields(container);

    // No form fields yet on page 0 of generic pages — click Apply and wait
    if (page === 0 && fields.length === 0 && !isInternshala() && !isGoogleForms()) {
      const applyBtn = findPlatformApplyButton();
      if (applyBtn) {
        applyBtn.scrollIntoView({ behavior: "smooth", block: "center" });
        await sleep(300);
        applyBtn.click();
        await waitForFields(8000);
        container = getFormContainer();
        fields = extractFormFields(container);
      }
    }

    // Couldn't find a form (or reached a confirmation/review screen) — show Done/Skip
    if (fields.length === 0) {
      saveLearnedQAPairs(allQAPairs);
      showGenericReviewBanner(job, resolveForwardButton(container) as HTMLButtonElement | null);
      return;
    }

    // Fill this page with AI
    const { blocked } = await copilotAiFill(container, fields, job);
    allQAPairs.push(...collectFilledQAPairs(fields));

    if (blocked.length > 0) {
      saveLearnedQAPairs(allQAPairs);
      showCopilotToast(
        `⚠️ Copilot needs your help: "${blocked[0]}"${blocked.length > 1 ? ` +${blocked.length - 1} more` : ""} couldn't be answered.`,
        "#d97706"
      );
      chrome.runtime.sendMessage({
        type: "COPILOT_BLOCKED",
        jobId: job.id,
        blockedFields: blocked,
      });
      return;
    }

    const forwardBtn = resolveForwardButton(container);
    if (!forwardBtn || !isIntermediateStepButton(forwardBtn)) {
      saveLearnedQAPairs(allQAPairs);
      showGenericReviewBanner(job, forwardBtn as HTMLButtonElement | null);
      return;
    }

    // Intermediate step (Next / Continue / Save & Continue / Review) — advance and wait for new fields
    const prevSig = fields.map((f) => f.label).join("|");
    showCopilotToast(`Copilot: advancing to step ${page + 2}…`, "#2563eb");
    forwardBtn.click();

    const deadline = Date.now() + 5000;
    let advanced = false;
    while (Date.now() < deadline) {
      await sleep(350);
      const nextContainer = getFormContainer();
      const nextFields = getCurrentPageFields(nextContainer);
      const nextSig = nextFields.map((f) => f.label).join("|");
      if (nextSig !== prevSig) {
        advanced = true;
        break;
      }
    }

    if (!advanced) {
      // Page didn't change (e.g., validation error) — pause for user review
      saveLearnedQAPairs(allQAPairs);
      showGenericReviewBanner(job, forwardBtn as HTMLButtonElement | null);
      return;
    }
  }

  saveLearnedQAPairs(allQAPairs);
  showGenericReviewBanner(job, resolveForwardButton(getFormContainer()) as HTMLButtonElement | null);
}

async function copilotAiFill(
  _container: HTMLElement,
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
        platform: detectPlatform(),
        formFields: fields.map(({ element: _el, ...rest }) => rest),
      },
    };

    const timer = setTimeout(() => resolve({ blocked: ["Request timed out"] }), 45_000);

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

// ─── Review banner ────────────────────────────────────────────────────────────

function showGenericReviewBanner(job: CopilotJob, submitBtn: HTMLButtonElement | null): void {
  document.getElementById("ja-copilot-banner")?.remove();

  // Highlight submit button
  if (submitBtn) {
    submitBtn.style.outline = "3px solid #2563eb";
    submitBtn.style.outlineOffset = "2px";
    submitBtn.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  const banner = document.createElement("div");
  banner.id = "ja-copilot-banner";
  banner.style.cssText = [
    "position:fixed", "bottom:24px", "left:50%", "transform:translateX(-50%)",
    "z-index:2147483647", "background:#1e293b", "color:#f8fafc",
    "border-radius:12px", "padding:14px 18px", "font-size:13px",
    "box-shadow:0 4px 24px rgba(0,0,0,0.35)", "min-width:320px", "max-width:420px",
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
  ].join(";");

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

// ─── Platform-specific apply button finder ────────────────────────────────────

function findPlatformApplyButton(): HTMLElement | null {
  const candidates = Array.from(document.querySelectorAll<HTMLElement>(
    'button, a, [role="button"], input[type="submit"], input[type="button"]'
  ));
  const text = (el: HTMLElement) =>
    ((el as HTMLInputElement).value || el.textContent || el.getAttribute("aria-label") || "")
      .replace(/\s+/g, " ").trim().toLowerCase();

  for (const el of candidates) {
    if (text(el).includes("easy apply") && isVisible(el)) return el;
  }
  for (const el of candidates) {
    const t = text(el);
    if ((t === "apply now" || t === "apply" || t === "apply now ›") && isVisible(el)) return el;
  }
  for (const el of candidates) {
    if (text(el).includes("apply") && isVisible(el)) return el;
  }
  return null;
}

async function waitForFields(timeoutMs: number): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (hasEnoughFields()) return;
    await sleep(400);
  }
}

// ─── Page metadata ────────────────────────────────────────────────────────────

function getJobTitle(): string | undefined {
  const selectors = [
    "h1.posting-headline", "h1.job-title", "h1[data-test='job-title']",
    "h1.app-title", ".job-title h1", "h1", "[class*='job-title']",
    "[class*='jobTitle']", "[class*='posting-title']",
  ];
  for (const sel of selectors) {
    const text = document.querySelector(sel)?.textContent?.trim();
    if (text && text.length > 2 && text.length < 120) return text;
  }
  return document.title.split(" - ")[0].trim() || undefined;
}

function getCompanyName(): string | undefined {
  const selectors = [
    ".company-name", ".employer-name", ".posting-categories span",
    "[class*='company' i]", "[class*='employer' i]", "[data-company]",
  ];
  for (const sel of selectors) {
    const text = document.querySelector(sel)?.textContent?.trim();
    if (text && text.length > 1 && text.length < 80) return text;
  }
  return undefined;
}

// ─── Toast ────────────────────────────────────────────────────────────────────

function showErrorToast(message: string) {
  document.getElementById("ja-error-toast")?.remove();
  const toast = document.createElement("div");
  toast.id = "ja-error-toast";
  toast.style.cssText = [
    "position:fixed", "bottom:140px", "right:24px", "z-index:2147483647",
    "background:#fef2f2", "color:#991b1b", "border:1px solid #fecaca",
    "border-radius:8px", "padding:10px 16px", "font-size:13px",
    "max-width:300px", "box-shadow:0 2px 8px rgba(0,0,0,0.15)",
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
  ].join(";");
  toast.textContent = `Job Applier AI: ${message}`;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 7000);
}

function showCopilotToast(message: string, color: string): void {
  document.getElementById("ja-cp-toast")?.remove();
  const toast = document.createElement("div");
  toast.id = "ja-cp-toast";
  toast.style.cssText = [
    "position:fixed", "bottom:140px", "right:24px", "z-index:2147483647",
    `background:${color}`, "color:#fff", "border-radius:8px",
    "padding:10px 16px", "font-size:13px", "max-width:320px",
    "box-shadow:0 2px 8px rgba(0,0,0,0.2)",
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif",
  ].join(";");
  toast.textContent = message;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 8000);
}

// ─── Form detection ───────────────────────────────────────────────────────────

function hasEnoughFields(): boolean {
  if (isInternshala()) return getInternshalaContainer() !== null;
  if (isGoogleForms()) {
    return (
      document.querySelector('[role="radiogroup"], [role="group"] [role="checkbox"]') !== null ||
      document.querySelector('input[type="text"][aria-label], textarea[aria-label]') !== null
    );
  }
  const inputs = Array.from(document.querySelectorAll<HTMLElement>(
    "input[type=text], input[type=email], input[type=tel], input:not([type]), textarea, select"
  ));
  for (const el of inputs) {
    if (isVisible(el) && getLabelFor(el)) return true;
  }
  return false;
}

function getFormContainer(): HTMLElement {
  if (isInternshala()) return getInternshalaContainer() ?? document.body;
  return (
    document.querySelector<HTMLElement>(
      "#application_form, .application-form, " +
      "form.posting-apply, form[id*='apply' i], form[class*='apply' i], " +
      "form[id*='application' i], form[class*='application' i], " +
      "main form, [role='main'] form, .content-container form, #content form, form"
    ) ?? document.body
  );
}

// ─── Initialisation ───────────────────────────────────────────────────────────

function tryInit() {
  if (!hasEnoughFields()) return;

  if (isInternshala()) {
    const container = getInternshalaContainer();
    if (container && !container.querySelector(`#${FILL_BTN_ID}`)) {
      injectFillButton(container);
    }
    return;
  }

  if (initDone) return;
  initDone = true;

  const container = getFormContainer();
  injectFillButton(container);

  // Re-inject button on multi-step navigation (debounced MutationObserver)
  let debounce: ReturnType<typeof setTimeout> | null = null;
  const observer = new MutationObserver(() => {
    if (isFillingForm) return;
    if (debounce) clearTimeout(debounce);
    debounce = setTimeout(() => {
      if (hasEnoughFields()) injectFillButton(getFormContainer());
    }, 600);
  });
  observer.observe(document.body, { childList: true, subtree: true });
}

if (typeof chrome !== "undefined" && chrome.runtime) {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", tryInit);
  } else {
    tryInit();
  }

  // SPA navigation (React Router / History API)
  let _lastUrl = window.location.href;
  new MutationObserver(() => {
    const url = window.location.href;
    if (url !== _lastUrl) {
      _lastUrl = url;
      initDone = false;
      document.getElementById(FILL_BTN_ID)?.remove();
      setTimeout(tryInit, 1000);
    }
  }).observe(document.documentElement, { subtree: true, childList: true });
}

function sleep(ms: number): Promise<void> { return new Promise((r) => setTimeout(r, ms)); }
