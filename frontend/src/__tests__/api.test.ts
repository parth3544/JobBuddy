/**
 * Tests for the API client utility functions.
 * No React dependencies — pure logic tests.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { authHeader, request, api, preloadAppData, clearApiPreloadCache } from "@/lib/api";

// ─── authHeader ───────────────────────────────────────────────────────────────

describe("authHeader", () => {
  beforeEach(() => {
    // Reset localStorage before each test
    localStorage.clear();
  });

  it("returns empty object when no token is stored", () => {
    expect(authHeader()).toEqual({});
  });

  it("returns Authorization header when token is in localStorage", () => {
    localStorage.setItem("auth_token", "test-jwt-token");
    expect(authHeader()).toEqual({ Authorization: "Bearer test-jwt-token" });
  });

  it("returns empty object after token is removed", () => {
    localStorage.setItem("auth_token", "token");
    localStorage.removeItem("auth_token");
    expect(authHeader()).toEqual({});
  });
});

// ─── request ─────────────────────────────────────────────────────────────────

describe("request", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    global.fetch = fetchMock;
    localStorage.clear();
  });

  afterEach(() => {
    vi.resetAllMocks();
  });

  it("calls fetch with the correct path and Content-Type header", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ id: "1" }),
    });
    await request("/profile/");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/profile/",
      expect.objectContaining({
        headers: expect.objectContaining({ "Content-Type": "application/json" }),
      })
    );
  });

  it("includes Authorization header when token exists", async () => {
    localStorage.setItem("auth_token", "my-token");
    fetchMock.mockResolvedValueOnce({ ok: true, json: async () => ({}) });
    await request("/profile/");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/profile/",
      expect.objectContaining({
        headers: expect.objectContaining({ Authorization: "Bearer my-token" }),
      })
    );
  });

  it("returns parsed JSON on success", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ name: "Parth" }),
    });
    const result = await request<{ name: string }>("/profile/");
    expect(result.name).toBe("Parth");
  });

  it("extracts detail from FastAPI JSON error response", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 404,
      statusText: "Not Found",
      text: async () => JSON.stringify({ detail: "Profile not found" }),
    });
    await expect(request("/profile/")).rejects.toThrow("Profile not found");
  });

  it("replaces the host's HTML 502 page with a plain message", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 502,
      statusText: "Bad Gateway",
      text: async () => '<!DOCTYPE html> <html lang="en"><head><title>502</title></head></html>',
    });
    await expect(request("/jobs/trigger")).rejects.toThrow(/server is restarting or busy/);
  });

  it("keeps a JSON detail even on a 502 from our own proxy", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 502,
      statusText: "Bad Gateway",
      text: async () => JSON.stringify({ detail: "Backend service unavailable" }),
    });
    await expect(request("/jobs/trigger")).rejects.toThrow("Backend service unavailable");
  });

  it("extracts validation errors from FastAPI detail array", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 422,
      statusText: "Unprocessable Entity",
      text: async () => JSON.stringify({ detail: [{ msg: "field required" }, { msg: "invalid email" }] }),
    });
    await expect(request("/auth/register")).rejects.toThrow("field required, invalid email");
  });

  it("falls back to plain text when body is not JSON", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 401,
      statusText: "Unauthorized",
      text: async () => "Not authenticated",
    });
    await expect(request("/profile/")).rejects.toThrow("Not authenticated");
  });

  it("falls back to status text when response body is empty", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 500,
      statusText: "Internal Server Error",
      text: async () => "",
    });
    await expect(request("/profile/")).rejects.toThrow("500 Internal Server Error");
  });

  it("clears both auth_token and user_email on 401 response", async () => {
    localStorage.setItem("auth_token", "stale-token");
    localStorage.setItem("user_email", "alice@example.com");
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 401,
      statusText: "Unauthorized",
      text: async () => "Invalid token",
    });
    await expect(request("/profile/")).rejects.toThrow("Invalid token");
    expect(localStorage.getItem("auth_token")).toBeNull();
    expect(localStorage.getItem("user_email")).toBeNull();
  });

  it("passes method and body for POST requests", async () => {
    fetchMock.mockResolvedValueOnce({ ok: true, json: async () => ({}) });
    await request("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: "a@b.com", password: "pass" }),
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/login",
      expect.objectContaining({ method: "POST" })
    );
  });
});

// ─── api.ats.check ────────────────────────────────────────────────────────────

describe("api.ats.check", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    global.fetch = fetchMock;
    localStorage.clear();
  });

  afterEach(() => {
    vi.resetAllMocks();
  });

  it("posts FormData to /api/ats/check without an Authorization header", async () => {
    localStorage.setItem("auth_token", "should-not-be-required");
    fetchMock.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ overall_score: 80 }),
    });

    const res = await api.ats.check({
      resumeText: "Sample resume text long enough for check",
      jobDescription: "Python FastAPI developer",
    });

    expect(res.overall_score).toBe(80);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/ats/check");
    expect(init.method).toBe("POST");
    expect(init.headers).toBeUndefined();
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).get("resume_text")).toBe("Sample resume text long enough for check");
    expect((init.body as FormData).get("job_description")).toBe("Python FastAPI developer");
  });

  it("extracts detail error message on failure", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      status: 422,
      statusText: "Unprocessable Entity",
      text: async () => JSON.stringify({ detail: "Could not parse this PDF." }),
    });

    await expect(api.ats.check({ resumeText: "short" })).rejects.toThrow("Could not parse this PDF.");
  });
});

describe("preloadAppData deduplication", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    global.fetch = fetchMock;
    localStorage.clear();
    clearApiPreloadCache();
  });

  afterEach(() => {
    vi.resetAllMocks();
  });

  it("shares in-flight GET promise with request() so /jobs/queue/page is not fetched twice", async () => {
    localStorage.setItem("auth_token", "tok");
    let resolveFirst!: (val: unknown) => void;
    fetchMock.mockImplementationOnce(
      () => new Promise((resolve) => { resolveFirst = resolve; })
    );

    preloadAppData();
    const pagePromise = request("/jobs/queue/page?status=queued&match_config_location=true&level=__config__&order=best&offset=0&limit=20");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    resolveFirst({ ok: true, status: 200, json: async () => ({ items: [], total: 0 }) });
    const data = await pagePromise;
    expect(data).toEqual({ items: [], total: 0 });
  });

  it("requests /jobs/dashboard via api.jobs.getDashboard and clears dashboard cache on logout", async () => {
    localStorage.setItem("auth_token", "tok");
    localStorage.setItem("jb_dashboard_cache_v1", JSON.stringify({ data: { readyJobs: 3 } }));
    fetchMock.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        applications: [],
        stats: { queued: 3, applying: 0, done: 0, failed: 0, skipped: 0, paused: 0, pending_enrichment: 0, total: 3 },
        blocked_questions_count: 0,
        paused_job_count: 0,
        auto_pilot_enabled: true,
      }),
    });

    const summary = await api.jobs.getDashboard();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/jobs/dashboard",
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: "Bearer tok" }) })
    );
    expect(summary.stats.queued).toBe(3);

    clearApiPreloadCache();
    expect(localStorage.getItem("jb_dashboard_cache_v1")).toBeNull();
  });
});
