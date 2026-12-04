import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { AvailableJobsPanel } from "@/components/jobs/AvailableJobsPanel";
import { api, QueuedJobItem } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    jobs: {
      getQueue: vi.fn(),
      getConfig: vi.fn(),
      getSearchStatus: vi.fn(),
      autoApply: vi.fn(),
      autoApplyBulk: vi.fn(),
      deleteJob: vi.fn(),
      bulkDeleteJobs: vi.fn(),
      clearAllQueue: vi.fn(),
      analyzeMatch: vi.fn(),
    },
  },
}));

vi.mock("@/hooks/useViewedJobs", () => ({
  useViewedJobs: () => ({
    viewedIds: new Set<string>(),
    markViewed: vi.fn(),
  }),
}));

function makeJob(idx: number): QueuedJobItem {
  return {
    id: `job-${idx}`,
    job_url: `https://example.com/jobs/${idx}`,
    job_title: `Software Developer ${idx}`,
    company_name: `Company ${idx}`,
    location: "Gurugram",
    status: "queued",
    queued_at: new Date(Date.now() - idx * 1000).toISOString(),
    salary_text: null,
    description_snippet: null,
    easy_apply: false,
    source: "linkedin",
    blocked_fields: null,
    error_message: null,
    match_score: null,
    match_reason: null,
    match_verdict: null,
    skills: ["Python"],
    experience_years: null,
    job_level: null,
    job_type: null,
    description: null,
    enrich_status: "done",
  };
}

describe("AvailableJobsPanel pagination & mobile Auto-Apply", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (api.jobs.getConfig as ReturnType<typeof vi.fn>).mockResolvedValue({
      keywords: ["Software Developer"],
      experience_levels: [],
      job_types: [],
    });
    (api.jobs.getSearchStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      searching: false,
      pending_enrichment: 0,
      queued: 25,
      last_run_at: null,
      platforms: ["linkedin"],
      enabled: true,
    });
  });

  it("paginates 25 jobs at 20 per page and advances to page 2", async () => {
    const jobs = Array.from({ length: 25 }, (_, i) => makeJob(i + 1));
    (api.jobs.getQueue as ReturnType<typeof vi.fn>).mockResolvedValue(jobs);

    render(<AvailableJobsPanel />);

    await waitFor(() => {
      expect(screen.getByText("Software Developer 1")).toBeInTheDocument();
    });
    expect(screen.queryByText("Software Developer 21")).not.toBeInTheDocument();
    expect(screen.getByText("Page 1 of 2")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(screen.getByText("Software Developer 21")).toBeInTheDocument();
    expect(screen.queryByText("Software Developer 1")).not.toBeInTheDocument();
    expect(screen.getByText("Page 2 of 2")).toBeInTheDocument();
  });

  it("triggers cloud Auto-Apply for a job without requiring desktop extension", async () => {
    (api.jobs.getQueue as ReturnType<typeof vi.fn>).mockResolvedValue([makeJob(1)]);
    (api.jobs.autoApply as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "applying",
      id: "job-1",
      task_id: "t-1",
    });

    render(<AvailableJobsPanel />);

    await waitFor(() => {
      expect(screen.getByText("Software Developer 1")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Auto-apply" }));

    await waitFor(() => {
      expect(api.jobs.autoApply).toHaveBeenCalledWith("job-1");
      expect(screen.getByText(/Auto-apply started in the cloud/i)).toBeInTheDocument();
    });
  });
});
