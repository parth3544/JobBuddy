// Shared types used across content scripts, background service worker, and popup

export interface FormField {
  label: string;
  fieldType: "text" | "textarea" | "dropdown" | "radio" | "checkbox" | "date" | "number";
  options: string[];
  required: boolean;
  /** DOM reference — only used in content scripts, never serialised over postMessage */
  element?: Element;
}

export interface FieldAnswer {
  label: string;
  value: string | string[];
  confidence: number; // 0.0–1.0
  reasoning?: string;
}

export type Platform =
  | "linkedin"
  | "greenhouse"
  | "lever"
  | "workday"
  | "indeed"
  | "smartrecruiters"
  | "jobvite"
  | "icims"
  | "taleo"
  | "google_forms"
  | "internshala"
  | "generic";

export interface ApplyRequest {
  jobUrl: string;
  jobTitle?: string;
  companyName?: string;
  platform: Platform;
  formFields: FormField[];
}

export interface ApplyResponse {
  applicationId: string;
  answers: FieldAnswer[];
  lowConfidenceFields: string[];
}

export interface QAPair {
  question: string;
  answer: string;
}

/** A job from the backend queue that the copilot will process. */
export interface CopilotJob {
  id: string;
  jobUrl: string;
  jobTitle?: string;
  companyName?: string;
  easyApply: boolean;
}

// ─── Messages (content script ↔ service worker ↔ popup) ──────────────────────

export type ExtensionMessage =
  // ── AI fill request/response ────────────────────────────────────────────────
  | { type: "APPLY_REQUEST"; payload: ApplyRequest }
  | { type: "APPLY_RESPONSE"; payload: ApplyResponse }
  | { type: "APPLY_ERROR"; error: string }

  // ── Q&A learning ───────────────────────────────────────────────────────────
  | { type: "LEARN_QA"; pairs: QAPair[] }
  | { type: "LEARN_QA_DONE"; saved: number }

  // ── Auth relay ──────────────────────────────────────────────────────────────
  | { type: "GET_AUTH_TOKEN" }
  | { type: "AUTH_TOKEN"; token: string | null }

  // ── Job discovery (queue jobs from search pages) ────────────────────────────
  | { type: "QUEUE_JOBS"; jobs: Array<{
      jobUrl: string;
      jobTitle?: string;
      companyName?: string;
      location?: string;
      salaryText?: string;
      descriptionSnippet?: string;
      easyApply: boolean;
      source: string;
    }> }
  | { type: "QUEUE_JOBS_DONE"; added: number; skipped: number }

  // ── Copilot: service worker → content script ────────────────────────────────
  /** Open this job tab, fill the form with AI, then show a review banner. Do NOT auto-submit. */
  | { type: "COPILOT_FILL"; job: CopilotJob }

  // ── Copilot: content script → service worker ────────────────────────────────
  /** User reviewed the filled form and clicked "Mark Done" in the banner. */
  | { type: "COPILOT_MARK_DONE"; jobId: string }
  /** User clicked "Skip" — move to the next queued job without marking this one done. */
  | { type: "COPILOT_SKIP"; jobId: string }
  /** Required field(s) couldn't be answered — pause job so user can fill them manually. */
  | { type: "COPILOT_BLOCKED"; jobId: string; blockedFields: string[]; error?: string }
  /** Content script detected a regular (non-Easy-Apply) apply link — open it as new tracked tab. */
  | { type: "COPILOT_OPEN_EXTERNAL"; jobId: string; url: string }

  // ── Copilot: popup ↔ service worker ────────────────────────────────────────
  | { type: "GET_COPILOT_STATE" }
  | { type: "COPILOT_STATE"; enabled: boolean; currentJob: CopilotJob | null }
  | { type: "SET_COPILOT"; enabled: boolean }
  /** Popup: skip the job copilot is currently working on and move to the next. */
  | { type: "COPILOT_SKIP_CURRENT" }
  /** Popup: bring the copilot's job tab into focus. */
  | { type: "FOCUS_COPILOT_TAB" }

  // ── CDP real-click relay ────────────────────────────────────────────────────
  /** Content script → SW: perform a real OS-level click at (x, y) via Chrome DevTools Protocol.
   *  Used when simulateClick() is blocked by LinkedIn's isTrusted guard. */
  | { type: "CDP_CLICK_APPLY"; x: number; y: number }
  | { type: "CDP_CLICK_DONE"; ok: boolean }

  // ── LLM status ──────────────────────────────────────────────────────────────
  | { type: "CHECK_LLM_STATUS" }
  | { type: "LLM_STATUS"; configured: boolean; provider?: string; hint?: string };
