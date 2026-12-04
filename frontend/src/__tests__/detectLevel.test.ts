import { describe, it, expect } from "vitest";
import { detectLevel } from "@/lib/utils";

describe("detectLevel", () => {
  it("uses a level the title states over a years range", () => {
    // Regression: shown as "Junior" because "2-6 years" was checked first.
    expect(detectLevel("Senior Software Engineer( Senior FDE) - Customer Engineering", "2-6 years")).toBe("senior");
    expect(detectLevel("Software Engineering Intern", "0-1 years")).toBe("intern");
  });

  it("falls back to years when the title states no level", () => {
    expect(detectLevel("Software Engineer", "2-6 years")).toBe("mid"); // frontend uses the range midpoint
  });
});
