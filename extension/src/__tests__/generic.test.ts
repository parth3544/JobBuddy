/**
 * Tests for generic ATS & Google Forms extraction.
 */
import { describe, it, expect, beforeEach } from "vitest";
import { extractFormFields, extractGoogleFormFields, isIntermediateStepButton } from "../content/generic";

beforeEach(() => {
  document.body.innerHTML = "";
});

describe("extractFormFields (generic ATS)", () => {
  it("extracts wrapped radio labels instead of opaque numeric values", () => {
    const form = document.createElement("form");
    form.innerHTML = `
      <fieldset>
        <legend>Sponsorship required? *</legend>
        <label><input type="radio" name="sponsor" value="1" /> Yes</label>
        <label><input type="radio" name="sponsor" value="0" /> No</label>
      </fieldset>
    `;
    document.body.appendChild(form);

    const fields = extractFormFields(form);
    expect(fields).toHaveLength(1);
    expect(fields[0].label).toBe("Sponsorship required?");
    expect(fields[0].options).toEqual(["Yes", "No"]);
    expect(fields[0].required).toBe(true);
  });

  it("extracts standalone unnamed checkboxes, aria-required inputs, and contenteditable boxes", () => {
    const form = document.createElement("form");
    form.innerHTML = `
      <label for="city">City</label>
      <input id="city" type="text" aria-required="true" />
      <label><input type="checkbox" /> I agree to terms</label>
      <div contenteditable="true" aria-label="Additional info"></div>
    `;
    document.body.appendChild(form);

    const fields = extractFormFields(form);
    expect(fields.map((f) => f.label)).toEqual([
      "I agree to terms",
      "City",
      "Additional info",
    ]);
    expect(fields[1].required).toBe(true);
    expect(fields[2].fieldType).toBe("textarea");
  });

  it("traverses open Shadow DOM inputs", () => {
    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <label for="wd-name">Legal Name</label>
      <input id="wd-name" type="text" required />
    `;
    document.body.appendChild(host);

    const fields = extractFormFields(document.body);
    expect(fields).toHaveLength(1);
    expect(fields[0].label).toBe("Legal Name");
    expect(fields[0].required).toBe(true);
  });
});

describe("extractGoogleFormFields", () => {
  it("detects required questions, email/date inputs, and role=listbox dropdowns", () => {
    document.body.innerHTML = `
      <div role="listitem">
        <div role="heading">Work Email *</div>
        <input type="email" aria-label="Work Email" aria-required="true" />
      </div>
      <div role="listitem">
        <div role="heading">Available Start Date</div>
        <input type="date" aria-label="Available Start Date" />
      </div>
      <div role="listitem">
        <div role="heading">Preferred Office *</div>
        <div role="listbox" aria-label="Preferred Office" aria-required="true">
          <div role="option" data-value="Choose">Choose</div>
          <div role="option" data-value="Remote">Remote</div>
          <div role="option" data-value="NYC">NYC</div>
        </div>
      </div>
    `;

    const fields = extractGoogleFormFields();
    expect(fields).toHaveLength(3);
    expect(fields[0]).toMatchObject({ label: "Preferred Office", fieldType: "dropdown", required: true, options: ["Remote", "NYC"] });
    expect(fields[1]).toMatchObject({ label: "Work Email", fieldType: "text", required: true });
    expect(fields[2]).toMatchObject({ label: "Available Start Date", fieldType: "date", required: false });
  });
});

describe("isIntermediateStepButton", () => {
  it("distinguishes Next/Continue step buttons from final Submit buttons", () => {
    const nextBtn = document.createElement("button");
    nextBtn.textContent = "Save and Continue";
    expect(isIntermediateStepButton(nextBtn)).toBe(true);

    const submitBtn = document.createElement("button");
    submitBtn.setAttribute("type", "submit");
    submitBtn.textContent = "Submit Application";
    expect(isIntermediateStepButton(submitBtn)).toBe(false);

    const nextSubmitInput = document.createElement("input");
    nextSubmitInput.type = "submit";
    nextSubmitInput.value = "Next";
    expect(isIntermediateStepButton(nextSubmitInput)).toBe(true);
  });
});
