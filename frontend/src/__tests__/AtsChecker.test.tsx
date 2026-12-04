/**
 * Tests for the public no-login ATS Score Checker page and AuthGuard public allowance.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { AuthGuard } from "@/components/AuthGuard";
import AtsCheckerPage from "@/app/ats-checker/page";
import { api, ATSScoreCheckResult } from "@/lib/api";

const mockReplace = vi.fn();
let mockPathname = "/ats-checker";

vi.mock("next/navigation", () => ({
  usePathname: () => mockPathname,
  useRouter: () => ({ replace: mockReplace, push: vi.fn() }),
}));

const SAMPLE_RESULT: ATSScoreCheckResult = {
  overall_score: 84,
  grade: "Good",
  mode: "jd_match",
  pillars: [
    {
      key: "keywords",
      label: "Keyword & Skill Alignment",
      score: 28,
      max_score: 35,
      weight: 0.35,
      status: "strong",
      findings: ["Matched 4 of 5 extracted job-description keywords."],
    },
    {
      key: "experience",
      label: "Experience & Seniority Fit",
      score: 18,
      max_score: 20,
      weight: 0.2,
      status: "strong",
      findings: ["Estimated 6 years of experience meets the 5+ year requirement."],
    },
  ],
  matched_keywords: ["Python", "FastAPI", "PostgreSQL", "Docker"],
  missing_keywords: ["Terraform"],
  recommendations: [
    {
      priority: "medium",
      category: "Keywords",
      message: "Incorporate missing job-description keywords where truthful: Terraform.",
    },
  ],
  parsed_summary: {
    name: "Parth Bajaj",
    email: "parth@example.com",
    phone: "+1 555-123-4567",
    location: "San Francisco, CA",
    linkedin_url: "https://linkedin.com/in/parthbajaj",
    github_url: "https://github.com/parthbajaj",
    years_of_experience: 6,
    detected_skills: ["Python", "FastAPI", "PostgreSQL", "Docker"],
    detected_sections: ["summary", "skills", "experience", "education"],
    word_count: 420,
    page_count: null,
  },
};

describe("AuthGuard public ATS checker route", () => {
  beforeEach(() => {
    localStorage.clear();
    mockReplace.mockClear();
    mockPathname = "/ats-checker";
  });

  it("renders children on /ats-checker without redirecting to /login when unauthenticated", () => {
    render(
      <AuthGuard>
        <div>Public ATS Tool</div>
      </AuthGuard>
    );
    expect(screen.getByText("Public ATS Tool")).toBeInTheDocument();
    expect(mockReplace).not.toHaveBeenCalled();
  });
});

describe("AtsCheckerPage (no login required)", () => {
  beforeEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("submits pasted resume and JD without login and renders score breakdown", async () => {
    const checkSpy = vi.spyOn(api.ats, "check").mockResolvedValueOnce(SAMPLE_RESULT);

    render(<AtsCheckerPage />);

    // No saved-resume button when unauthenticated
    expect(screen.queryByRole("button", { name: /Use my saved resume/i })).not.toBeInTheDocument();

    // Switch to Paste Text tab
    fireEvent.click(screen.getByRole("button", { name: /Paste Text/i }));

    fireEvent.change(screen.getByLabelText(/Resume Text/i), {
      target: {
        value:
          "Parth Bajaj parth@example.com SKILLS Python FastAPI PostgreSQL Docker EXPERIENCE Built APIs 2020-2025",
      },
    });
    fireEvent.change(screen.getByLabelText(/Job Description/i), {
      target: {
        value: "Looking for Senior Backend Engineer with Python, FastAPI, PostgreSQL, Terraform.",
      },
    });

    fireEvent.click(screen.getByRole("button", { name: /Check ATS Score/i }));

    await waitFor(() => {
      expect(screen.getByText("84")).toBeInTheDocument();
    });
    expect(checkSpy).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Good")).toBeInTheDocument();
    expect(screen.getByText("Keyword & Skill Alignment")).toBeInTheDocument();
    expect(screen.getByText("Terraform")).toBeInTheDocument();
    expect(screen.getByText(/Incorporate missing job-description keywords/i)).toBeInTheDocument();
  });

  it("shows 'Use my saved resume' shortcut only when signed in and loads profile resume", async () => {
    localStorage.setItem("auth_token", "jwt-123");
    vi.spyOn(api.profile, "get").mockResolvedValueOnce({
      id: "1",
      user_id: "u1",
      full_name: "Parth",
      phone: null,
      location: null,
      linkedin_url: null,
      github_url: null,
      resume_text: "Saved resume content with Python and FastAPI experience from 2020 to 2025.",
    });

    render(<AtsCheckerPage />);

    const loadBtn = await screen.findByRole("button", { name: /Use my saved resume/i });
    fireEvent.click(loadBtn);

    await waitFor(() => {
      expect(screen.getByLabelText(/Resume Text/i)).toHaveValue(
        "Saved resume content with Python and FastAPI experience from 2020 to 2025."
      );
    });
  });
});
