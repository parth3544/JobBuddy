import { describe, it, expect } from "vitest";
import { QueuedJobItem } from "@/lib/api";
import {
  filterAvailableJobs,
  sortAvailableJobs,
  primaryCity,
  parseSalaryNum,
  toggleInList,
  locationMatchesConfig,
  splitConfigLocations,
  JobFilterCriteria,
} from "@/lib/jobFilters";

function makeJob(overrides: Partial<QueuedJobItem> = {}): QueuedJobItem {
  return {
    id: "1",
    job_url: "https://example.com/job/1",
    job_title: "Backend Engineer",
    company_name: "Acme",
    location: "Bengaluru, India",
    status: "queued",
    queued_at: "2026-11-29T10:00:00Z",
    salary_text: null,
    description_snippet: null,
    easy_apply: true,
    source: "linkedin",
    blocked_fields: null,
    error_message: null,
    match_score: null,
    match_reason: null,
    match_verdict: null,
    skills: null,
    experience_years: null,
    job_level: null,
    job_type: null,
    description: null,
    enrich_status: null,
    ...overrides,
  };
}

const DEFAULT_CRITERIA: JobFilterCriteria = {
  searchQuery: "",
  sourceFilter: "",
  levelFilter: "__config__",
  locationFilter: "",
  verdictFilter: "",
  viewedFilter: "all",
  configLevels: [],
  configJobTypes: [],
};

describe("jobFilters", () => {
  it("normalizes primaryCity for remote and multi-part locations", () => {
    expect(primaryCity("Remote (India)")).toBe("Remote");
    expect(primaryCity("Noida, Uttar Pradesh")).toBe("Noida");
    expect(primaryCity(null)).toBe("");
  });

  it("parses salary strings including LPA and ignores undisclosed", () => {
    expect(parseSalaryNum("12 LPA")).toBe(12000);
    expect(parseSalaryNum("$120,000")).toBe(120000);
    expect(parseSalaryNum("Not Disclosed")).toBe(-1);
    expect(parseSalaryNum(null)).toBe(-1);
  });

  it("filters by searchQuery, viewed state, and config levels", () => {
    const jobs = [
      makeJob({ id: "1", job_title: "Junior Python Dev", company_name: "Alpha" }),
      makeJob({ id: "2", job_title: "Senior Staff Architect", company_name: "Beta", job_level: "senior" }),
    ];

    const filtered = filterAvailableJobs(
      jobs,
      { ...DEFAULT_CRITERIA, configLevels: ["entry"], viewedFilter: "new" },
      new Set(["2"]),
    );
    expect(filtered.map((j) => j.id)).toEqual(["1"]);
  });

  it("sorts by salary descending with missing salaries at the bottom", () => {
    const jobs = [
      makeJob({ id: "1", salary_text: null }),
      makeJob({ id: "2", salary_text: "$90,000" }),
      makeJob({ id: "3", salary_text: "$140,000" }),
    ];

    const sorted = sortAvailableJobs(jobs, "salary", []);
    expect(sorted.map((j) => j.id)).toEqual(["3", "2", "1"]);
  });

  it("toggles items immutably in a list", () => {
    expect(toggleInList(["a", "b"], "b")).toEqual(["a"]);
    expect(toggleInList(["a"], "c")).toEqual(["a", "c"]);
  });

  it("matches exact/typo tokens dynamically and rejects unrelated cities", () => {
    expect(locationMatchesConfig("Gurugram, India", "Gurugram")).toBe(true);
    expect(locationMatchesConfig("Gurgaon, India", "Gurgoan")).toBe(true);
    expect(locationMatchesConfig("Mumbai, Maharashtra", "Gurugram")).toBe(false);
    expect(locationMatchesConfig("Bengaluru, Karnataka", "Gurugram")).toBe(false);
  });

  it("respects remoteOnly when enabled", () => {
    expect(locationMatchesConfig("Remote (India)", "Gurugram", true)).toBe(true);
    expect(locationMatchesConfig("Gurugram, India", "Gurugram", true)).toBe(false);
  });

  it("supports multiple semicolon-separated locations while preserving commas", () => {
    expect(splitConfigLocations("San Francisco, CA; Bengaluru; Gurugram")).toEqual([
      "San Francisco, CA",
      "Bengaluru",
      "Gurugram",
    ]);
    expect(locationMatchesConfig("Bengaluru, India", "Gurugram; Bengaluru")).toBe(true);
    expect(locationMatchesConfig("Gurugram, India", "Gurugram; Bengaluru")).toBe(true);
    expect(locationMatchesConfig("Mumbai, India", "Gurugram; Bengaluru")).toBe(false);
  });
});
