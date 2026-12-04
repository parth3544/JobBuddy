/**
 * Tests for fillForm, fillField, and showReviewOverlay
 *
 * Creates mock DOM elements and verifies that values are set correctly
 * and React-compatible events are dispatched.
 */
import { describe, it, expect, beforeEach, vi } from "vitest";
import { fillForm, fillField, showReviewOverlay, findForwardButton } from "../content/form-filler";
import type { FormField, ApplyResponse } from "../types";

beforeEach(() => {
  document.body.innerHTML = "";
});

// ─── fillField — text/textarea ────────────────────────────────────────────

describe("fillField — text inputs", () => {
  it("sets value and fires input+change events", () => {
    const input = document.createElement("input");
    input.type = "text";
    document.body.appendChild(input);

    const inputSpy = vi.fn();
    const changeSpy = vi.fn();
    input.addEventListener("input", inputSpy);
    input.addEventListener("change", changeSpy);

    const field: FormField = { label: "Name", fieldType: "text", options: [], required: true, element: input };
    fillField(field, "Parth Bajaj");

    expect(input.value).toBe("Parth Bajaj");
    expect(inputSpy).toHaveBeenCalledOnce();
    expect(changeSpy).toHaveBeenCalledOnce();
  });

  it("fills textarea", () => {
    const ta = document.createElement("textarea");
    document.body.appendChild(ta);
    const field: FormField = { label: "Bio", fieldType: "textarea", options: [], required: false, element: ta };
    fillField(field, "Hello world");
    expect(ta.value).toBe("Hello world");
  });

  it("fills number input as string", () => {
    const input = document.createElement("input");
    input.type = "number";
    document.body.appendChild(input);
    const field: FormField = { label: "Salary", fieldType: "number", options: [], required: false, element: input };
    fillField(field, "75000");
    expect(input.value).toBe("75000");
  });
});

// ─── fillField — dropdown ─────────────────────────────────────────────────

describe("fillField — dropdown", () => {
  function makeSelect(options: string[]): HTMLSelectElement {
    const sel = document.createElement("select");
    options.forEach((text) => {
      const opt = document.createElement("option");
      opt.text = text;
      opt.value = text.toLowerCase().replace(/ /g, "-");
      sel.appendChild(opt);
    });
    document.body.appendChild(sel);
    return sel;
  }

  it("selects the matching option (exact match)", () => {
    const sel = makeSelect(["0-1 years", "1-3 years", "3-5 years", "5+ years"]);
    const field: FormField = {
      label: "Experience",
      fieldType: "dropdown",
      options: ["0-1 years", "1-3 years", "3-5 years", "5+ years"],
      required: true,
      element: sel,
    };
    fillField(field, "3-5 years");
    expect(sel.options[sel.selectedIndex].text).toBe("3-5 years");
  });

  it("selects case-insensitively", () => {
    const sel = makeSelect(["Yes", "No"]);
    const field: FormField = { label: "Q", fieldType: "dropdown", options: ["Yes", "No"], required: true, element: sel };
    fillField(field, "yes");
    expect(sel.options[sel.selectedIndex].text).toBe("Yes");
  });

  it("does not change selection when value not found", () => {
    const sel = makeSelect(["Yes", "No"]);
    sel.selectedIndex = 0;
    const field: FormField = { label: "Q", fieldType: "dropdown", options: ["Yes", "No"], required: false, element: sel };
    fillField(field, "Maybe");
    // Should stay at index 0 (Yes) — no crash
    expect(sel.selectedIndex).toBe(0);
  });
});

// ─── fillField — radio ────────────────────────────────────────────────────

describe("fillField — radio", () => {
  function makeRadioGroup(name: string, options: string[]): HTMLInputElement[] {
    const form = document.createElement("form");
    const radios: HTMLInputElement[] = [];
    options.forEach((val) => {
      const id = `radio-${val}`;
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = name;
      radio.value = val;
      radio.id = id;
      const label = document.createElement("label");
      label.htmlFor = id;
      label.textContent = val;
      form.appendChild(radio);
      form.appendChild(label);
      radios.push(radio);
    });
    document.body.appendChild(form);
    return radios;
  }

  it("checks the matching radio by value", () => {
    const radios = makeRadioGroup("auth", ["Yes", "No"]);
    const field: FormField = {
      label: "Work authorization",
      fieldType: "radio",
      options: ["Yes", "No"],
      required: true,
      element: radios[0],
    };
    fillField(field, "No");
    expect(radios[1].checked).toBe(true);
    expect(radios[0].checked).toBe(false);
  });

  it("checks the matching radio by label text", () => {
    const radios = makeRadioGroup("relocate", ["Yes", "No"]);
    const field: FormField = {
      label: "Relocate",
      fieldType: "radio",
      options: ["Yes", "No"],
      required: false,
      element: radios[0],
    };
    fillField(field, "Yes");
    expect(radios[0].checked).toBe(true);
  });
});

// ─── showReviewOverlay ────────────────────────────────────────────────────

describe("showReviewOverlay", () => {
  function makeResponse(overrides: Partial<ApplyResponse> = {}): ApplyResponse {
    return {
      applicationId: "test-id",
      answers: [
        { label: "Name", value: "Parth", confidence: 0.95 },
        { label: "Experience", value: "3-5 years", confidence: 0.85 },
      ],
      lowConfidenceFields: [],
      ...overrides,
    };
  }

  it("injects the overlay into the modal", () => {
    const modal = document.createElement("div");
    document.body.appendChild(modal);
    showReviewOverlay(modal, [], makeResponse());
    expect(modal.querySelector("#ja-review-overlay")).not.toBeNull();
  });

  it("shows green success message when all fields are high confidence", () => {
    const modal = document.createElement("div");
    document.body.appendChild(modal);
    showReviewOverlay(modal, [], makeResponse());
    const overlay = modal.querySelector("#ja-review-overlay") as HTMLElement;
    expect(overlay.textContent).toContain("high confidence");
    // jsdom normalizes hex to rgb()
    expect(overlay.style.borderTopColor).toBe("rgb(22, 163, 74)");
  });

  it("shows warning when there are low-confidence fields", () => {
    const modal = document.createElement("div");
    document.body.appendChild(modal);
    const response = makeResponse({
      lowConfidenceFields: ["Experience"],
      answers: [
        { label: "Experience", value: "3-5", confidence: 0.4, reasoning: "No data found" },
      ],
    });
    showReviewOverlay(modal, [], response);
    const overlay = modal.querySelector("#ja-review-overlay") as HTMLElement;
    expect(overlay.textContent).toContain("Experience");
    expect(overlay.textContent).toContain("No data found");
    // jsdom normalizes hex to rgb()
    expect(overlay.style.borderTopColor).toBe("rgb(217, 119, 6)");
  });

  it("replaces existing overlay on re-call", () => {
    const modal = document.createElement("div");
    document.body.appendChild(modal);
    showReviewOverlay(modal, [], makeResponse());
    showReviewOverlay(modal, [], makeResponse());
    expect(modal.querySelectorAll("#ja-review-overlay")).toHaveLength(1);
  });

  it("dismiss button removes the overlay", () => {
    const modal = document.createElement("div");
    document.body.appendChild(modal);
    showReviewOverlay(modal, [], makeResponse());
    const btn = modal.querySelector("button") as HTMLButtonElement;
    btn.click();
    expect(modal.querySelector("#ja-review-overlay")).toBeNull();
  });
});

// ─── fillForm (integration) ───────────────────────────────────────────────

describe("fillForm", () => {
  it("fills multiple fields and shows overlay", () => {
    const modal = document.createElement("div");

    const nameInput = document.createElement("input");
    nameInput.type = "text";
    modal.appendChild(nameInput);

    document.body.appendChild(modal);

    const fields: FormField[] = [
      { label: "Full name", fieldType: "text", options: [], required: true, element: nameInput },
    ];
    const response: ApplyResponse = {
      applicationId: "abc-123",
      answers: [{ label: "Full name", value: "Parth Bajaj", confidence: 0.95 }],
      lowConfidenceFields: [],
    };

    fillForm(modal, fields, response);

    expect(nameInput.value).toBe("Parth Bajaj");
    expect(modal.querySelector("#ja-review-overlay")).not.toBeNull();
  });

  it("skips fields with no matching answer", () => {
    const modal = document.createElement("div");
    const input = document.createElement("input");
    input.type = "text";
    input.value = "original";
    modal.appendChild(input);
    document.body.appendChild(modal);

    const fields: FormField[] = [
      { label: "Unknown field", fieldType: "text", options: [], required: false, element: input },
    ];
    const response: ApplyResponse = {
      applicationId: "x",
      answers: [{ label: "Different field", value: "value", confidence: 1.0 }],
      lowConfidenceFields: [],
    };

    fillForm(modal, fields, response);
    expect(input.value).toBe("original"); // Not changed
  });
});


// ─── Cross-site ATS edge cases ─────────────────────────────────────────────

describe("cross-site form-fill edge cases", () => {
  it("matches dropdown by value, loose dashes, or word-boundary prefix", () => {
    const sel = document.createElement("select");
    [
      { text: "Select...", value: "" },
      { text: "3 – 5 years", value: "mid" },
      { text: "Yes, I am authorized to work", value: "US_AUTH" },
    ].forEach(({ text, value }) => {
      const opt = document.createElement("option");
      opt.text = text;
      opt.value = value;
      sel.appendChild(opt);
    });
    document.body.appendChild(sel);

    const field: FormField = { label: "Exp", fieldType: "dropdown", options: [], required: true, element: sel };
    fillField(field, "3-5 years");
    expect(sel.value).toBe("mid");

    fillField(field, "Yes");
    expect(sel.value).toBe("US_AUTH");
  });

  it("handles radio IDs with special characters (Workday/Greenhouse) and wrapped labels", () => {
    const form = document.createElement("form");
    form.innerHTML = `
      <label><input type="radio" id="q:12[0]" name="work_auth" value="1" /> Yes</label>
      <label><input type="radio" id="q:12[1]" name="work_auth" value="0" /> No</label>
    `;
    document.body.appendChild(form);
    const radios = Array.from(form.querySelectorAll<HTMLInputElement>("input[type=radio]"));

    const field: FormField = {
      label: "Authorized?",
      fieldType: "radio",
      options: ["Yes", "No"],
      required: true,
      element: radios[0],
    };
    fillField(field, "Yes");
    expect(radios[0].checked).toBe(true);
    expect(radios[1].checked).toBe(false);
  });

  it("handles single boolean consent checkbox and contenteditable rich text", () => {
    const form = document.createElement("form");
    form.innerHTML = `
      <label><input type="checkbox" name="consent" value="agree" /> I agree</label>
      <div contenteditable="true" role="textbox" aria-label="Cover note"></div>
    `;
    document.body.appendChild(form);
    const cb = form.querySelector<HTMLInputElement>("input[type=checkbox]")!;
    const editor = form.querySelector<HTMLElement>('[contenteditable="true"]')!;

    fillField({ label: "Consent", fieldType: "checkbox", options: ["I agree"], required: true, element: cb }, "Yes");
    expect(cb.checked).toBe(true);

    fillField({ label: "Cover note", fieldType: "textarea", options: [], required: false, element: editor }, "Excited to apply!");
    expect(editor.textContent).toBe("Excited to apply!");
  });

  it("finds input[type=submit] and skips disabled forward buttons", () => {
    const form = document.createElement("form");
    form.innerHTML = `
      <button type="button" disabled>Submit</button>
      <input type="submit" value="Submit Application" />
    `;
    document.body.appendChild(form);
    const btn = findForwardButton(form);
    expect(btn?.tagName).toBe("INPUT");
  });

  it("escapes HTML in low-confidence field labels inside review overlay", () => {
    const modal = document.createElement("div");
    document.body.appendChild(modal);
    showReviewOverlay(modal, [], {
      applicationId: "id-1",
      answers: [],
      lowConfidenceFields: ["<img src=x onerror=alert(1)>"],
    });
    expect(modal.querySelector("img")).toBeNull();
    expect(modal.textContent).toContain("<img src=x onerror=alert(1)>");
  });
});
