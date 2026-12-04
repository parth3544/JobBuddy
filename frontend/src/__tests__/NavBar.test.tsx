/**
 * Tests for the simplified NavBar component.
 * Verifies primary plain-English links, Account dropdown behavior, and hidden routes.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { NavBar } from "@/components/NavBar";

const mockPush = vi.fn();
let mockPathname = "/dashboard";

vi.mock("next/navigation", () => ({
  usePathname: () => mockPathname,
  useRouter: () => ({ push: mockPush }),
}));

const mockLogout = vi.fn();
const mockAuth = {
  email: "alex@example.com",
  isAuthenticated: true,
  logout: mockLogout,
};

vi.mock("@/hooks/useAuth", () => ({
  useAuth: () => mockAuth,
}));

describe("NavBar", () => {
  beforeEach(() => {
    mockPathname = "/dashboard";
    mockAuth.isAuthenticated = true;
    mockPush.mockClear();
    mockLogout.mockClear();
  });

  it("renders the plain-English primary links and Account menu without ATS Checker", () => {
    render(<NavBar />);
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/dashboard");
    expect(screen.getByRole("link", { name: "Find Jobs" })).toHaveAttribute("href", "/jobs");
    expect(screen.queryByRole("link", { name: "ATS Checker" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "My Resume" })).toHaveAttribute("href", "/profile");
    expect(screen.getByRole("link", { name: "Ask AI" })).toHaveAttribute("href", "/chat");
    expect(screen.getByRole("link", { name: "Applied" })).toHaveAttribute("href", "/history");
    expect(screen.getByRole("button", { name: /Account/i })).toBeInTheDocument();
  });

  it("hides on login, landing, and unauthenticated /ats-checker pages", () => {
    mockPathname = "/login";
    const { container, rerender } = render(<NavBar />);
    expect(container).toBeEmptyDOMElement();

    mockPathname = "/";
    rerender(<NavBar />);
    expect(container).toBeEmptyDOMElement();

    mockPathname = "/ats-checker";
    mockAuth.isAuthenticated = false;
    rerender(<NavBar />);
    expect(container).toBeEmptyDOMElement();

    mockAuth.isAuthenticated = true;
    rerender(<NavBar />);
    expect(screen.getByRole("link", { name: "Home" })).toBeInTheDocument();
  });

  it("marks the active primary link with aria-current='page'", () => {
    mockPathname = "/jobs";
    render(<NavBar />);
    expect(screen.getByRole("link", { name: "Find Jobs" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
  });

  it("opens Account dropdown to show Browser Helper, Settings, and Log out, and closes on Escape", () => {
    render(<NavBar />);
    const accountBtn = screen.getByRole("button", { name: /Account/i });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    fireEvent.click(accountBtn);
    expect(screen.getByRole("menu")).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /Browser Helper/i })).toHaveAttribute("href", "/extension");
    expect(screen.getByRole("menuitem", { name: /Settings/i })).toHaveAttribute("href", "/settings");
    expect(screen.getByText("alex@example.com")).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("logs out and redirects to /login from Account menu", () => {
    render(<NavBar />);
    fireEvent.click(screen.getByRole("button", { name: /Account/i }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Log out/i }));

    expect(mockLogout).toHaveBeenCalledTimes(1);
    expect(mockPush).toHaveBeenCalledWith("/login");
  });
});
