/**
 * Tests for the ConfidenceBadge component.
 * Verifies correct color coding and percentage display.
 */
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ConfidenceBadge } from "@/components/ConfidenceBadge";

describe("ConfidenceBadge", () => {
  it("displays the score as a rounded percentage", () => {
    render(<ConfidenceBadge score={0.85} />);
    expect(screen.getByText("85%")).toBeInTheDocument();
  });

  it("rounds to the nearest integer", () => {
    render(<ConfidenceBadge score={0.876} />);
    expect(screen.getByText("88%")).toBeInTheDocument();
  });

  it("shows green for high confidence (>= 0.8)", () => {
    const { container } = render(<ConfidenceBadge score={0.9} />);
    expect(container.firstChild).toHaveClass("bg-green-100", "text-green-800");
  });

  it("shows yellow for medium confidence (>= 0.6 and < 0.8)", () => {
    const { container } = render(<ConfidenceBadge score={0.7} />);
    expect(container.firstChild).toHaveClass("bg-yellow-100", "text-yellow-800");
  });

  it("shows red for low confidence (< 0.6)", () => {
    const { container } = render(<ConfidenceBadge score={0.4} />);
    expect(container.firstChild).toHaveClass("bg-red-100", "text-red-800");
  });

  it("handles 0 score", () => {
    const { container } = render(<ConfidenceBadge score={0} />);
    expect(screen.getByText("0%")).toBeInTheDocument();
    expect(container.firstChild).toHaveClass("bg-red-100");
  });

  it("handles perfect score of 1.0", () => {
    const { container } = render(<ConfidenceBadge score={1.0} />);
    expect(screen.getByText("100%")).toBeInTheDocument();
    expect(container.firstChild).toHaveClass("bg-green-100");
  });

  it("boundary: 0.8 is green (not yellow)", () => {
    const { container } = render(<ConfidenceBadge score={0.8} />);
    expect(container.firstChild).toHaveClass("bg-green-100");
  });

  it("boundary: 0.6 is yellow (not red)", () => {
    const { container } = render(<ConfidenceBadge score={0.6} />);
    expect(container.firstChild).toHaveClass("bg-yellow-100");
  });

  it("has a title attribute with the percentage", () => {
    render(<ConfidenceBadge score={0.75} />);
    expect(screen.getByTitle("Confidence: 75%")).toBeInTheDocument();
  });
});
