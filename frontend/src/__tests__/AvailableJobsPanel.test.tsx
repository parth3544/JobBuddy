import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { AvailableJobsPanel, clearJobsPanelCache } from "@/components/jobs/AvailableJobsPanel";
import { api, QueuedJobItem, QueuePageParams } from "@/lib/api";
import { postedAgo } from "@/components/jobs/AvailableJobsPanel";

vi.mock("@/lib/api", () => ({
  api: {
    jobs: {
      getQueue: vi.fn(),
      getQueuePage: vi.fn(),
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

describe("AvailableJobsPanel server paging & mobile Auto-Apply", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    clearJobsPanelCache();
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

  /** Fake server: pages through `all` like GET /jobs/queue/page. */
  function serveJobs(all: QueuedJobItem[]) {
    (api.jobs.getQueuePage as ReturnType<typeof vi.fn>).mockImplementation(async (p: QueuePageParams) => {
      const offset = p.offset ?? 0;
      const limit = p.limit ?? 20;
      return {
        items: all.slice(offset, offset + limit),
        total: all.length,
        offset,
        limit,
        facets: { sources: ["linkedin"], locations: ["Gurugram"], levels: ["other"], unscored: all.length },
      };
    });
  }

  it("loads 20 jobs max per page and navigates with Next / Previous", async () => {
    serveJobs(Array.from({ length: 45 }, (_, i) => makeJob(i + 1)));

    render(<AvailableJobsPanel />);

    await waitFor(() => {
      expect(screen.getByText("Software Developer 1")).toBeInTheDocument();
    });
    expect(screen.getByText("Software Developer 20")).toBeInTheDocument();
    expect(screen.queryByText("Software Developer 21")).not.toBeInTheDocument();
    expect(api.jobs.getQueuePage).toHaveBeenCalledWith(
      expect.objectContaining({ offset: 0, limit: 20, status: "queued", order: "best" })
    );

    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    await waitFor(() => {
      expect(screen.getByText("Software Developer 21")).toBeInTheDocument();
    });
    expect(screen.queryByText("Software Developer 1")).not.toBeInTheDocument();
    expect(api.jobs.getQueuePage).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 20, limit: 20 }));

    fireEvent.click(screen.getByRole("button", { name: "Previous" }));

    await waitFor(() => {
      expect(screen.getByText("Software Developer 1")).toBeInTheDocument();
    });
    expect(screen.queryByText("Software Developer 21")).not.toBeInTheDocument();
  });

  it("sends the search text to the server instead of filtering in the browser", async () => {
    serveJobs([makeJob(1)]);
    render(<AvailableJobsPanel />);
    await waitFor(() => expect(screen.getByText("Software Developer 1")).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText("Search jobs"), { target: { value: "python" } });

    await waitFor(() => {
      expect(api.jobs.getQueuePage).toHaveBeenLastCalledWith(expect.objectContaining({ q: "python", offset: 0 }));
    });
  });

  it("formats the posted date as a relative age", () => {
    const now = Date.UTC(2026, 11, 4, 12);
    expect(postedAgo(null, now)).toBeNull();
    expect(postedAgo("2026-12-04T08:00:00", now)).toBe("today");
    expect(postedAgo("2026-12-03T08:00:00", now)).toBe("1 day ago");
    expect(postedAgo("2026-11-29T08:00:00", now)).toBe("5 days ago");
    expect(postedAgo("2026-11-01T08:00:00", now)).toBe("4 weeks ago");
  });

  it("triggers cloud Auto-Apply for a job without requiring desktop extension", async () => {
    serveJobs([makeJob(1)]);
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
