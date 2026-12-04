import { describe, it, expect, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useViewedJobs } from "@/hooks/useViewedJobs";

describe("useViewedJobs", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("isolates viewed post IDs per user_email in localStorage", () => {
    localStorage.setItem("user_email", "alice@example.com");
    const { result: aliceHook, unmount: unmountAlice } = renderHook(() =>
      useViewedJobs()
    );

    act(() => {
      aliceHook.current.markViewed("job-101");
    });
    expect(aliceHook.current.viewedIds.has("job-101")).toBe(true);
    unmountAlice();

    // Switch active account to Bob
    localStorage.setItem("user_email", "bob@example.com");
    const { result: bobHook } = renderHook(() => useViewedJobs());

    expect(bobHook.current.viewedIds.has("job-101")).toBe(false);

    act(() => {
      bobHook.current.markViewed("job-202");
    });
    expect(bobHook.current.viewedIds.has("job-202")).toBe(true);
    expect(bobHook.current.viewedIds.has("job-101")).toBe(false);
  });
});
