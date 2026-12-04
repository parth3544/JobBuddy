/**
 * Tests for extractFormFields and getLabelFor
 *
 * Uses jsdom (via vitest environment) to create mock LinkedIn modal HTML.
 * Each test creates a minimal DOM fragment matching a specific LinkedIn pattern.
 */
import { describe, it, expect, beforeEach } from "vitest";
import { extractFormFields, getLabelFor } from "../content/linkedin";

// Helper: create a fresh modal div in the jsdom document
function makeModal(html: string): HTMLElement {
  const modal = document.createElement("div");
  modal.innerHTML = html;
  document.body.appendChild(modal);
  return modal;
}

beforeEach(() => {
  document.body.innerHTML = "";
});

// ─── getLabelFor ────────────────────────────────────────────────────────────

describe("getLabelFor", () => {
  it("finds label via for= attribute", () => {
    const modal = makeModal(`
      <div>
        <label for="email-input">Email address</label>
        <input id="email-input" type="email" />
      </div>
    `);
    const input = modal.querySelector("input")!;
    expect(getLabelFor(input, modal)).toBe("Email address");
  });

  it("falls back to aria-label", () => {
    const modal = makeModal(`
      <input aria-label="Phone number" type="tel" />
    `);
    const input = modal.querySelector("input")!;
    expect(getLabelFor(input, modal)).toBe("Phone number");
  });

  it("falls back to wrapping <label>", () => {
    const modal = makeModal(`
      <label>Years of experience <input type="number" /></label>
    `);
    const input = modal.querySelector("input")!;
    const result = getLabelFor(input, modal);
    expect(result).toContain("Years of experience");
  });

  it("falls back to LinkedIn container label", () => {
    const modal = makeModal(`
      <div class="fb-dash-form-element">
        <label>Work authorization</label>
        <input type="text" />
      </div>
    `);
    const input = modal.querySelector("input")!;
    expect(getLabelFor(input, modal)).toBe("Work authorization");
  });

  it("returns null when no label found", () => {
    const modal = makeModal(`<input type="text" />`);
    const input = modal.querySelector("input")!;
    expect(getLabelFor(input, modal)).toBeNull();
  });
});

// ─── extractFormFields ─────────────────────────────────────────────────────

describe("extractFormFields — text inputs", () => {
  it("extracts a labelled text input", () => {
    const modal = makeModal(`
      <label for="fn">First name</label>
      <input id="fn" type="text" required />
    `);
    const fields = extractFormFields(modal);
    expect(fields).toHaveLength(1);
    expect(fields[0].label).toBe("First name");
    expect(fields[0].fieldType).toBe("text");
    expect(fields[0].required).toBe(true);
  });

  it("extracts a date input", () => {
    const modal = makeModal(`
      <label for="start">Start date</label>
      <input id="start" type="date" />
    `);
    const fields = extractFormFields(modal);
    expect(fields[0].fieldType).toBe("date");
  });

  it("extracts a number input", () => {
    const modal = makeModal(`
      <label for="salary">Expected salary</label>
      <input id="salary" type="number" />
    `);
    const fields = extractFormFields(modal);
    expect(fields[0].fieldType).toBe("number");
  });

  it("skips inputs with no label", () => {
    const modal = makeModal(`<input type="text" />`);
    expect(extractFormFields(modal)).toHaveLength(0);
  });

  it("skips hidden inputs", () => {
    const modal = makeModal(`
      <label for="h">Hidden</label>
      <input id="h" type="hidden" />
    `);
    expect(extractFormFields(modal)).toHaveLength(0);
  });
});

describe("extractFormFields — textarea", () => {
  it("extracts textarea", () => {
    const modal = makeModal(`
      <label for="bio">Cover letter</label>
      <textarea id="bio"></textarea>
    `);
    const fields = extractFormFields(modal);
    expect(fields[0].fieldType).toBe("textarea");
    expect(fields[0].label).toBe("Cover letter");
  });
});

describe("extractFormFields — select dropdown", () => {
  it("extracts select with options, filters placeholder", () => {
    const modal = makeModal(`
      <label for="exp">Experience level</label>
      <select id="exp">
        <option>Select an option</option>
        <option value="entry">Entry level</option>
        <option value="mid">Mid level</option>
        <option value="senior">Senior level</option>
      </select>
    `);
    const fields = extractFormFields(modal);
    expect(fields[0].fieldType).toBe("dropdown");
    expect(fields[0].options).toEqual(["Entry level", "Mid level", "Senior level"]);
  });
});

describe("extractFormFields — radio groups", () => {
  it("extracts radio group via fieldset+legend", () => {
    const modal = makeModal(`
      <fieldset>
        <legend>Are you authorized to work?</legend>
        <input type="radio" id="r-yes" name="auth" value="Yes" />
        <label for="r-yes">Yes</label>
        <input type="radio" id="r-no" name="auth" value="No" />
        <label for="r-no">No</label>
      </fieldset>
    `);
    const fields = extractFormFields(modal);
    expect(fields).toHaveLength(1);
    expect(fields[0].label).toBe("Are you authorized to work?");
    expect(fields[0].fieldType).toBe("radio");
    expect(fields[0].options).toEqual(["Yes", "No"]);
  });

  it("extracts radio group via name fallback", () => {
    const modal = makeModal(`
      <label for="r1">Willing to relocate?</label>
      <input type="radio" id="r1" name="relocate" value="Yes" />
      <input type="radio" id="r2" name="relocate" value="No" />
    `);
    const fields = extractFormFields(modal);
    expect(fields).toHaveLength(1);
    expect(fields[0].fieldType).toBe("radio");
  });
});

describe("extractFormFields — no duplicates", () => {
  it("does not extract the same field twice", () => {
    const modal = makeModal(`
      <fieldset>
        <legend>Question</legend>
        <input type="radio" id="opt1" name="q" value="A" />
        <label for="opt1">A</label>
        <input type="radio" id="opt2" name="q" value="B" />
        <label for="opt2">B</label>
      </fieldset>
    `);
    // Both strategies (fieldset and name-based) could match — result should be 1 field
    const fields = extractFormFields(modal);
    expect(fields).toHaveLength(1);
  });
});
