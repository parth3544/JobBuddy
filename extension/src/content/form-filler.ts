/**
 * Form Filler — Phase 4
 *
 * Takes AI-generated answers and injects them into live ATS/job DOMs.
 * Shows a review overlay so the user can inspect answers and reasoning
 * before clicking Submit (we never auto-submit).
 *
 * FRAMEWORK COMPATIBILITY:
 * React 16+, Vue, Angular, Workday, Greenhouse, Lever, and LinkedIn SDUI track
 * input state via overridden property setters and synthetic events. Setting
 * `el.value = ...` directly is ignored by React's internal valueTracker.
 * `setNativeValue` invokes the native prototype setter and dispatches `input`,
 * `change`, and `blur` events so controlled inputs update reliably.
 *
 * RADIO/CHECKBOX STRATEGY:
 * The `element` stored on a FormField for radio/checkbox is the FIRST input
 * in the group. We resolve labels via `label[for]` (CSS-escaped), wrapping
 * `<label>`, `aria-label`, or `value`, and use multi-tier matching so slight
 * phrasing differences ("Yes" vs "Yes, I am authorized") still match.
 */

import type { FormField, ApplyResponse, FieldAnswer, QAPair } from "../types";

// CSS.escape polyfill — not available in all environments (e.g. vitest/jsdom)
export function cssEscape(s: string): string {
  if (typeof CSS !== "undefined" && CSS.escape) return CSS.escape(s);
  return s.replace(/([^\w-])/g, "\\$1");
}

const LOW_CONFIDENCE_THRESHOLD = 0.7;

export function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function normalizeText(s: string): string {
  return s.replace(/\s+/g, " ").trim().toLowerCase();
}

function normalizeLoose(s: string): string {
  return s
    .toLowerCase()
    .replace(/[\u2012-\u2015]/g, "-") // en/em dashes → hyphen
    .replace(/[^\w\s-]/g, " ")
    .replace(/\s*-\s*/g, "-")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Resolve the human-readable option label for a radio/checkbox input.
 * Supports explicit `label[for]`, wrapping `<label>`, `aria-label`, and `value`.
 */
export function getChoiceOptionLabel(
  input: HTMLInputElement,
  root: ParentNode = document
): string {
  if (input.id) {
    const escaped = cssEscape(input.id);
    const rootNode = input.getRootNode();
    const shadow = rootNode instanceof ShadowRoot ? rootNode : null;
    const lbl =
      shadow?.querySelector<HTMLLabelElement>(`label[for="${escaped}"]`) ??
      root.querySelector<HTMLLabelElement>(`label[for="${escaped}"]`) ??
      document.querySelector<HTMLLabelElement>(`label[for="${escaped}"]`);
    const text = lbl?.textContent?.replace(/\s+/g, " ").trim();
    if (text) return text;
  }

  const wrapping = input.closest("label");
  if (wrapping) {
    const clone = wrapping.cloneNode(true) as HTMLElement;
    clone.querySelectorAll("input,select,textarea,button").forEach((n) => n.remove());
    const text = clone.textContent?.replace(/\s+/g, " ").trim();
    if (text) return text;
  }

  const aria = input.getAttribute("aria-label")?.replace(/\s+/g, " ").trim();
  if (aria) return aria;

  return input.value.trim();
}

/**
 * Find the best matching candidate index for an answer string.
 * Tier 1: exact normalized match on label or value
 * Tier 2: punctuation/dash-normalized match
 * Tier 3: prefix match at word boundary ("Yes" → "Yes, I am authorized")
 * Tier 4: whole-word substring match (for answers ≥ 3 chars)
 */
export function matchOptionIndex(
  candidates: Array<{ label: string; value?: string }>,
  answer: string
): number {
  const target = normalizeText(answer);
  if (!target) return -1;

  // Tier 1: exact normalized match
  const exactIdx = candidates.findIndex(
    (c) =>
      normalizeText(c.label) === target ||
      (c.value !== undefined && normalizeText(c.value) === target)
  );
  if (exactIdx !== -1) return exactIdx;

  // Tier 2: loose normalized match
  const looseTarget = normalizeLoose(answer);
  if (looseTarget) {
    const looseIdx = candidates.findIndex(
      (c) =>
        normalizeLoose(c.label) === looseTarget ||
        (c.value !== undefined && normalizeLoose(c.value) === looseTarget)
    );
    if (looseIdx !== -1) return looseIdx;
  }

  // Tier 3: prefix match at word boundary (e.g., "Yes" vs "Yes, I have...")
  const escaped = target.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const prefixRe = new RegExp(`^${escaped}(?:\\b|[\\s,(/:\\-])`, "i");
  const prefixMatches = candidates
    .map((c, idx) => ({ idx, len: c.label.length, ok: prefixRe.test(normalizeText(c.label)) }))
    .filter((m) => m.ok)
    .sort((a, b) => a.len - b.len);
  if (prefixMatches.length > 0) return prefixMatches[0].idx;

  // Tier 4: whole-word containment (only for meaningful non-trivial answers)
  if (target.length >= 3) {
    const wordRe = new RegExp(`\\b${escaped}\\b`, "i");
    const wordMatches = candidates
      .map((c, idx) => ({ idx, len: c.label.length, ok: wordRe.test(normalizeText(c.label)) }))
      .filter((m) => m.ok)
      .sort((a, b) => a.len - b.len);
    if (wordMatches.length > 0) return wordMatches[0].idx;
  }

  return -1;
}

/** Set `.value` via native prototype setter so React/Vue controlled inputs update. */
function setNativeValue(
  el: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement,
  val: string
): void {
  const proto =
    el instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : el instanceof HTMLSelectElement
      ? HTMLSelectElement.prototype
      : HTMLInputElement.prototype;
  const descriptor = Object.getOwnPropertyDescriptor(proto, "value");
  if (descriptor?.set) {
    descriptor.set.call(el, val);
  } else {
    el.value = val;
  }
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  el.dispatchEvent(new FocusEvent("blur", { bubbles: true }));
}

/** Fill all form fields and show the review overlay. Exported for testing. */
export function fillForm(
  modal: HTMLElement,
  fields: FormField[],
  response: ApplyResponse
): void {
  const answerMap = new Map<string, FieldAnswer>(
    response.answers.map((a) => [a.label, a])
  );

  for (const field of fields) {
    const answer = answerMap.get(field.label);
    if (!answer || !field.element) continue;
    fillField(field, answer.value as string | string[]);
  }

  showReviewOverlay(modal, fields, response);
}

function isContentEditableEl(el: HTMLElement): boolean {
  const attr = el.getAttribute("contenteditable");
  return el.isContentEditable || attr === "true" || attr === "" || attr === "plaintext-only";
}

/** Fill a single field. Exported for testing. */
export function fillField(field: FormField, value: string | string[]): void {
  const el = field.element;
  if (!el) return;

  switch (field.fieldType) {
    case "text":
    case "textarea":
    case "number":
    case "date": {
      if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement) {
        setNativeValue(el, String(value));
      } else if (el instanceof HTMLElement && isContentEditableEl(el)) {
        el.focus();
        el.textContent = String(value);
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new FocusEvent("blur", { bubbles: true }));
      }
      break;
    }

    case "dropdown": {
      if (el instanceof HTMLSelectElement) {
        const opts = Array.from(el.options).map((o) => ({
          label: o.text.trim(),
          value: o.value,
        }));
        const idx = matchOptionIndex(opts, String(value));
        if (idx !== -1) {
          setNativeValue(el, el.options[idx].value);
        }
      } else if (
        el instanceof HTMLElement &&
        (el.getAttribute("role") === "listbox" || el.getAttribute("role") === "combobox")
      ) {
        fillAriaDropdown(el, String(value));
      }
      break;
    }

    case "radio": {
      if (el instanceof HTMLInputElement) {
        fillRadioGroup(el, String(value));
      } else if (el instanceof HTMLElement && el.getAttribute("role") === "radio") {
        // Google Forms / ARIA-based radio
        fillAriaRadioGroup(el, String(value));
      }
      break;
    }

    case "checkbox": {
      if (el instanceof HTMLInputElement) {
        const values = Array.isArray(value) ? value : [value];
        fillCheckboxGroup(el, values);
      } else if (el instanceof HTMLElement && el.getAttribute("role") === "checkbox") {
        // Google Forms / ARIA-based checkbox
        const values = Array.isArray(value) ? value : [String(value)];
        fillAriaCheckboxGroup(el, values);
      }
      break;
    }
  }
}

/**
 * Click an ARIA [role="listbox"] / [role="combobox"] and select the matching [role="option"].
 * Handles Google Forms dropdowns and custom React-Select / ATS dropdowns.
 */
function fillAriaDropdown(trigger: HTMLElement, answer: string): void {
  trigger.click();
  const findAndSelect = () => {
    const scope =
      trigger.closest('[role="dialog"], form, [role="listitem"]') ?? document;
    const options = Array.from(
      scope.querySelectorAll<HTMLElement>('[role="option"]')
    ).filter((o) => {
      const txt = (o.getAttribute("data-value") || o.textContent || "").trim();
      return txt && !/^(choose|select|pick|--)/i.test(txt);
    });
    const candidates = options.map((o) => ({
      label: (o.getAttribute("data-value") || o.textContent || "").replace(/\s+/g, " ").trim(),
      value: o.getAttribute("data-value") ?? undefined,
    }));
    const idx = matchOptionIndex(candidates, answer);
    if (idx !== -1) {
      options[idx].click();
      return true;
    }
    return false;
  };
  if (!findAndSelect()) {
    // Some widgets render the listbox portal asynchronously on the next frame
    setTimeout(findAndSelect, 80);
  }
}

/**
 * Check the radio input whose label or value matches `answer`.
 * Searches within the nearest form/dialog ancestor to scope the query.
 */
function fillRadioGroup(firstRadio: HTMLInputElement, answer: string): void {
  const scope =
    firstRadio.closest('[role="dialog"], form, fieldset, [data-test-modal-container]') ??
    document;

  const allRadios = firstRadio.name
    ? Array.from(
        scope.querySelectorAll<HTMLInputElement>(
          `input[type=radio][name="${cssEscape(firstRadio.name)}"]`
        )
      )
    : [firstRadio];

  const candidates = allRadios.map((r) => ({
    label: getChoiceOptionLabel(r, scope),
    value: r.value,
  }));

  const idx = matchOptionIndex(candidates, answer);
  if (idx !== -1) {
    const radio = allRadios[idx];
    radio.checked = true;
    radio.dispatchEvent(new Event("input", { bubbles: true }));
    radio.dispatchEvent(new Event("change", { bubbles: true }));
    radio.click(); // React often needs the click event too
  }
}

const BOOLEAN_YES = new Set(["yes", "true", "1", "checked", "agree", "i agree"]);
const BOOLEAN_NO = new Set(["no", "false", "0", "unchecked"]);

/**
 * Check all checkboxes whose labels/values appear in `answers`.
 * Handles single boolean consent checkboxes as well as multi-select checkbox groups.
 */
function fillCheckboxGroup(
  firstCheckbox: HTMLInputElement,
  answers: string[]
): void {
  const scope =
    firstCheckbox.closest('[role="dialog"], form, fieldset, [data-test-modal-container]') ??
    document;

  const allBoxes = firstCheckbox.name
    ? Array.from(
        scope.querySelectorAll<HTMLInputElement>(
          `input[type=checkbox][name="${cssEscape(firstCheckbox.name)}"]`
        )
      )
    : [firstCheckbox];

  // Single checkbox with boolean-like answer ("Yes" / "true" / "No" / "false")
  if (allBoxes.length === 1 && answers.length === 1) {
    const norm = normalizeText(answers[0]);
    if (BOOLEAN_YES.has(norm) || BOOLEAN_NO.has(norm)) {
      const shouldCheck = BOOLEAN_YES.has(norm);
      if (allBoxes[0].checked !== shouldCheck) {
        allBoxes[0].checked = shouldCheck;
        allBoxes[0].dispatchEvent(new Event("input", { bubbles: true }));
        allBoxes[0].dispatchEvent(new Event("change", { bubbles: true }));
      }
      return;
    }
  }

  const candidates = allBoxes.map((b) => ({
    label: getChoiceOptionLabel(b, scope),
    value: b.value,
  }));

  const matchedIndices = new Set<number>();
  for (const ans of answers) {
    // Support comma-separated answers returned as a single string
    const parts = ans.includes(",") && allBoxes.length > 1
      ? ans.split(",").map((s) => s.trim()).filter(Boolean)
      : [ans];
    for (const part of parts) {
      const idx = matchOptionIndex(candidates, part);
      if (idx !== -1) matchedIndices.add(idx);
    }
  }

  allBoxes.forEach((box, idx) => {
    const shouldCheck = matchedIndices.has(idx);
    if (box.checked !== shouldCheck) {
      box.checked = shouldCheck;
      box.dispatchEvent(new Event("input", { bubbles: true }));
      box.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
}

/**
 * Click the [role="radio"] element whose text, aria-label, or data-value matches `answer`.
 * Used for Google Forms multiple-choice questions.
 */
function fillAriaRadioGroup(firstOption: HTMLElement, answer: string): void {
  const group =
    firstOption.closest('[role="radiogroup"]') ??
    firstOption.parentElement;
  if (!group) return;
  const options = Array.from(group.querySelectorAll<HTMLElement>('[role="radio"]'));
  const candidates = options.map((o) => ({
    label: (o.getAttribute("data-value") || o.getAttribute("aria-label") || o.textContent || "")
      .replace(/\s+/g, " ")
      .trim(),
    value: o.getAttribute("data-value") ?? undefined,
  }));
  const idx = matchOptionIndex(candidates, answer);
  if (idx !== -1) {
    options[idx].click();
  }
}

/**
 * Check/uncheck [role="checkbox"] elements to match `answers`.
 * Used for Google Forms checkbox-grid questions.
 */
function fillAriaCheckboxGroup(firstOption: HTMLElement, answers: string[]): void {
  const group =
    firstOption.closest('[role="group"]') ??
    firstOption.parentElement;
  if (!group) return;
  const options = Array.from(group.querySelectorAll<HTMLElement>('[role="checkbox"]'));
  const candidates = options.map((o) => ({
    label: (o.getAttribute("data-value") || o.getAttribute("aria-label") || o.textContent || "")
      .replace(/\s+/g, " ")
      .trim(),
    value: o.getAttribute("data-value") ?? undefined,
  }));

  const matchedIndices = new Set<number>();
  for (const ans of answers) {
    const parts = ans.includes(",") && options.length > 1
      ? ans.split(",").map((s) => s.trim()).filter(Boolean)
      : [ans];
    for (const part of parts) {
      const idx = matchOptionIndex(candidates, part);
      if (idx !== -1) matchedIndices.add(idx);
    }
  }

  options.forEach((option, idx) => {
    const shouldCheck = matchedIndices.has(idx);
    const isChecked = option.getAttribute("aria-checked") === "true";
    if (shouldCheck !== isChecked) option.click();
  });
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

function summarizeReasoning(raw: string): string {
  const s = raw.toLowerCase();
  const retryMatch =
    raw.match(/retry[_\s]*delay\s*\{?\s*seconds\s*[=:]\s*(\d+)/i) ??
    raw.match(/please retry in\s+([\d.]+)s/i);
  const retryHint = retryMatch ? ` Retry in ${Math.ceil(parseFloat(retryMatch[1]))}s.` : "";

  if (s.includes("429") || s.includes("quota") || s.includes("resource_exhausted") || s.includes("rate limit")) {
    const clean = raw
      .replace(/\[[\s\S]*?\]/g, "")
      .replace(/violations\s*\{[\s\S]*?\}/g, "")
      .replace(/^(agent error:\s*)/i, "")
      .split("\n")[0].trim();
    const sentence = clean.split(/[.!]/)[0].trim().slice(0, 100);
    return `429: ${sentence || "Quota exceeded"}.${retryHint}`;
  }
  if (s.includes("401") || s.includes("invalid api key"))
    return "401: Invalid API key — check Settings.";
  const first = raw.replace(/^(agent error:\s*)/i, "").split("\n")[0].trim();
  return first.length > 120 ? first.slice(0, 117) + "…" : first;
}

/** Strip special characters before saving as Q&A pair. */
function cleanForQA(text: string): string {
  return text
    .replace(/[*†‡§¶#@]/g, "")           // required markers and symbols
    .replace(/\(required\)/gi, "")         // "(required)" text
    .replace(/[^\w\s.,?!'\-()]/g, " ")    // other non-alphanumeric chars → space
    .replace(/\s+/g, " ")
    .trim();
}

/** Find the forward navigation button (Next / Review / Submit / Continue). */
export function findForwardButton(modal: HTMLElement): HTMLElement | null {
  const btns = Array.from(
    modal.querySelectorAll<HTMLElement>('button, input[type="submit"], a[role="button"]')
  ).filter((b) => !(b as HTMLButtonElement).disabled && b.getAttribute("aria-disabled") !== "true");

  const labelOf = (b: HTMLElement) =>
    ((b instanceof HTMLInputElement ? b.value : b.textContent) ?? "")
      .replace(/\s+/g, " ")
      .trim()
      .toLowerCase();

  const forward = btns.find((b) => {
    const text = labelOf(b);
    return (
      text === "next" ||
      text === "review" ||
      text === "submit" ||
      text.includes("submit application") ||
      text === "continue" ||
      text === "save & continue" ||
      text === "save and continue" ||
      text === "apply" ||
      (b.getAttribute("type") === "submit" && !text.includes("back") && !text.includes("cancel"))
    );
  });
  return forward ?? null;
}

/** Highlight a field element with an amber outline to signal manual input needed. */
function highlightField(field: FormField): void {
  const el = field.element;
  if (!(el instanceof HTMLElement)) return;
  el.style.outline = "2px solid #d97706";
  el.style.outlineOffset = "2px";
  // Remove highlight when the user interacts with the field
  const clear = () => {
    el.style.outline = "";
    el.style.outlineOffset = "";
    el.removeEventListener("input", clear);
    el.removeEventListener("change", clear);
    el.removeEventListener("click", clear);
  };
  el.addEventListener("input", clear);
  el.addEventListener("change", clear);
  el.addEventListener("click", clear);
}

/** Scroll the first low-confidence field into view and focus it. */
function focusFirstLowConfidenceField(
  fields: FormField[],
  lowConfLabels: string[]
): void {
  const fieldMap = new Map(fields.map((f) => [f.label, f]));
  for (const label of lowConfLabels) {
    const field = fieldMap.get(label);
    if (!field?.element || !(field.element instanceof HTMLElement)) continue;
    field.element.scrollIntoView({ behavior: "smooth", block: "center" });
    if (
      field.element instanceof HTMLInputElement ||
      field.element instanceof HTMLTextAreaElement ||
      isContentEditableEl(field.element)
    ) {
      setTimeout(() => (field.element as HTMLElement).focus(), 350);
    }
    return;
  }
}

/**
 * Set up a one-time click listener on the forward button that saves ALL filled
 * field values as Q&A pairs so future applications use them without the LLM.
 *
 * Saves every non-empty text/textarea/radio/dropdown field — not just
 * low-confidence ones. Skips date and number fields (too job-specific).
 */
function setupAutoSaveOnSubmit(
  modal: HTMLElement,
  fields: FormField[],
  _lowConfLabels: string[]  // kept for API compatibility
): void {
  const btn = findForwardButton(modal);
  if (!btn) return;

  const handler = () => {
    btn.removeEventListener("click", handler);
    const pairs: QAPair[] = collectFilledQAPairs(fields);
    if (pairs.length > 0 && typeof chrome !== "undefined" && chrome.runtime?.sendMessage) {
      // Fire-and-forget — don't block form submission
      chrome.runtime.sendMessage({ type: "LEARN_QA", pairs });
    }
  };

  btn.addEventListener("click", handler);
}

/**
 * Read current DOM values from all filled fields and return them as Q&A pairs.
 * Exported so auto-pilot can call it before auto-submitting.
 */
export function collectFilledQAPairs(fields: FormField[]): QAPair[] {
  const pairs: QAPair[] = [];
  const SKIP_TYPES: FormField["fieldType"][] = ["date", "number"];

  for (const field of fields) {
    if (SKIP_TYPES.includes(field.fieldType)) continue;
    const rawVal = readFieldValue(field);
    const val = cleanForQA(rawVal);
    const q = cleanForQA(field.label);
    if (val && q) pairs.push({ question: q, answer: val });
  }
  return pairs;
}

// ─── Review overlay ────────────────────────────────────────────────────────────

/** Read the current DOM value of a field element. */
function readFieldValue(field: FormField): string {
  const el = field.element;
  if (!el) return "";
  if (el instanceof HTMLInputElement) {
    if (field.fieldType === "radio") {
      const scope = el.closest('[role="dialog"], form, fieldset') ?? document;
      const checked = el.name
        ? scope.querySelector<HTMLInputElement>(
            `input[type=radio][name="${cssEscape(el.name)}"]:checked`
          )
        : el.checked
        ? el
        : null;
      return checked ? getChoiceOptionLabel(checked, scope) : "";
    }
    if (field.fieldType === "checkbox") {
      const scope = el.closest('[role="dialog"], form, fieldset') ?? document;
      const all = el.name
        ? Array.from(
            scope.querySelectorAll<HTMLInputElement>(
              `input[type=checkbox][name="${cssEscape(el.name)}"]`
            )
          )
        : [el];
      const checked = all.filter((c) => c.checked);
      return checked.map((c) => getChoiceOptionLabel(c, scope)).join(", ");
    }
    return el.value.trim();
  }
  if (el instanceof HTMLTextAreaElement) return el.value.trim();
  if (el instanceof HTMLSelectElement) {
    const text = el.options[el.selectedIndex]?.text.trim() ?? "";
    // Skip default/unselected placeholder options
    if (!text || /^(select|choose|pick|--|not required)/i.test(text)) return "";
    return text;
  }
  if (el instanceof HTMLElement) {
    if (isContentEditableEl(el)) return (el.textContent ?? "").trim();
    if (el.getAttribute("role") === "radio") {
      const group = el.closest('[role="radiogroup"]') ?? el.parentElement;
      const checked = group?.querySelector<HTMLElement>('[role="radio"][aria-checked="true"]');
      return checked
        ? (checked.getAttribute("data-value") || checked.textContent || "").trim()
        : "";
    }
    if (el.getAttribute("role") === "checkbox") {
      const group = el.closest('[role="group"]') ?? el.parentElement;
      const checked = Array.from(
        group?.querySelectorAll<HTMLElement>('[role="checkbox"][aria-checked="true"]') ?? []
      );
      return checked
        .map((c) => (c.getAttribute("data-value") || c.textContent || "").trim())
        .filter(Boolean)
        .join(", ");
    }
  }
  return "";
}

/** Inject a sticky review banner at the bottom of the modal. Exported for testing. */
export function showReviewOverlay(
  modal: HTMLElement,
  fields: FormField[],
  response: ApplyResponse
): void {
  modal.querySelector("#ja-review-overlay")?.remove();

  const lowConf = response.lowConfidenceFields;
  const hasIssues = lowConf.length > 0;

  const overlay = document.createElement("div");
  overlay.id = "ja-review-overlay";
  overlay.setAttribute("role", "status");
  overlay.style.cssText = [
    "position:sticky",
    "bottom:0",
    "left:0",
    "right:0",
    hasIssues ? "background:#fffbeb" : "background:#f0fdf4",
    hasIssues ? "border-top:2px solid #d97706" : "border-top:2px solid #16a34a",
    "padding:10px 14px",
    "font-size:12px",
    "z-index:9999",
    "display:flex",
    "align-items:flex-start",
    "gap:8px",
    "flex-direction:column",
  ].join(";");

  // Summary line
  const summary = document.createElement("div");
  summary.style.cssText = "display:flex;align-items:center;gap:8px;width:100%;";
  const summaryText = document.createElement("span");
  summaryText.style.flex = "1";

  if (!hasIssues) {
    summaryText.textContent = "AI filled all fields with high confidence. Review and submit.";
    summaryText.style.color = "#15803d";
  } else {
    summaryText.innerHTML =
      `<strong>${lowConf.length} field(s) need review:</strong> ${escapeHtml(lowConf.join(", "))}`;
    summaryText.style.color = "#92400e";
  }

  const dismissBtn = document.createElement("button");
  dismissBtn.textContent = "✕";
  dismissBtn.title = "Dismiss";
  dismissBtn.style.cssText =
    "padding:2px 8px;border-radius:4px;border:1px solid #ccc;cursor:pointer;font-size:11px;background:#fff;";
  dismissBtn.onclick = () => overlay.remove();

  summary.append(summaryText, dismissBtn);
  overlay.append(summary);

  // Low-confidence field details
  if (hasIssues) {
    const details = document.createElement("div");
    details.style.cssText = "font-size:11px;color:#78350f;width:100%;";
    for (const ans of response.answers) {
      if (ans.confidence < LOW_CONFIDENCE_THRESHOLD && ans.reasoning) {
        const row = document.createElement("div");
        row.style.cssText = "margin-top:3px;";
        row.innerHTML = `<strong>${escapeHtml(ans.label)}:</strong> ${escapeHtml(summarizeReasoning(ans.reasoning))}`;
        details.appendChild(row);
      }
    }

    // "Jump to first field" button
    const jumpBtn = document.createElement("button");
    jumpBtn.textContent = "Go to first unanswered field";
    jumpBtn.style.cssText =
      "margin-top:5px;padding:3px 10px;border-radius:4px;border:1px solid #d97706;" +
      "background:#fffbeb;color:#92400e;font-size:11px;cursor:pointer;";
    jumpBtn.onclick = () => focusFirstLowConfidenceField(fields, lowConf);

    overlay.append(details, jumpBtn);

    // Highlight each low-confidence field
    for (const label of lowConf) {
      const field = fields.find((f) => f.label === label);
      if (field) highlightField(field);
    }
    // Small delay so the overlay renders before we scroll
    setTimeout(() => focusFirstLowConfidenceField(fields, lowConf), 200);
  }

  // Always save user-verified/edited answers when moving forward or submitting
  setupAutoSaveOnSubmit(modal, fields, lowConf);

  modal.append(overlay);
}
