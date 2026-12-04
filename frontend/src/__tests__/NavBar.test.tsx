/**
 * Tests for the NavBar: desktop top bar, mobile tab bar, Account menu and
 * the routes where the app chrome is hidden.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";
import { NavBar, showsAppNav } from "@/components/NavBar";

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

const desktopNav = () => within(screen.getByRole("navigation", { name: "Main navigation" }));
const tabBar = () => within(screen.getByRole("navigation", { name: "Tab bar" }));

describe("NavBar", () => {
  beforeEach(() => {
    mockPathname = "/dashboard";
    mockAuth.isAuthenticated = true;
    mockPush.mockClear();
    mockLogout.mockClear();
  });

  it("renders the five destinations in the desktop bar, without ATS Checker", () => {
    render(<NavBar />);
    const nav = desktopNav();
    expect(nav.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/dashboard");
    expect(nav.getByRole("link", { name: "Find jobs" })).toHaveAttribute("href", "/jobs");
    expect(nav.getByRole("link", { name: "My resume" })).toHaveAttribute("href", "/profile");
    expect(nav.getByRole("link", { name: "Ask AI" })).toHaveAttribute("href", "/chat");
    expect(nav.getByRole("link", { name: "Applied" })).toHaveAttribute("href", "/history");
    expect(nav.queryByRole("link", { name: "ATS Checker" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Account/i })).toBeInTheDocument();
  });

  it("renders the same destinations in the mobile tab bar", () => {
    render(<NavBar />);
    const tabs = tabBar();
    expect(tabs.getAllByRole("link")).toHaveLength(5);
    expect(tabs.getByRole("link", { name: "Jobs" })).toHaveAttribute("href", "/jobs");
    expect(tabs.getByRole("link", { name: "Resume" })).toHaveAttribute("href", "/profile");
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
    expect(desktopNav().getByRole("link", { name: "Home" })).toBeInTheDocument();
  });

  it("showsAppNav matches the hidden routes", () => {
    expect(showsAppNav("/login", true)).toBe(false);
    expect(showsAppNav("/", true)).toBe(false);
    expect(showsAppNav("/ats-checker", false)).toBe(false);
    expect(showsAppNav("/ats-checker", true)).toBe(true);
    expect(showsAppNav("/jobs", true)).toBe(true);
  });

  it("marks the active link with aria-current='page' in both bars", () => {
    mockPathname = "/jobs";
    render(<NavBar />);
    expect(desktopNav().getByRole("link", { name: "Find jobs" })).toHaveAttribute("aria-current", "page");
    expect(desktopNav().getByRole("link", { name: "Home" })).not.toHaveAttribute("aria-current");
    expect(tabBar().getByRole("link", { name: "Jobs" })).toHaveAttribute("aria-current", "page");
  });

  it("opens the Account menu with Browser helper, Settings and Log out, and closes on Escape", () => {
    render(<NavBar />);
    const accountBtn = screen.getByRole("button", { name: /Account/i });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    fireEvent.click(accountBtn);
    expect(screen.getByRole("menu")).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /Browser helper/i })).toHaveAttribute("href", "/extension");
    expect(screen.getByRole("menuitem", { name: /Settings/i })).toHaveAttribute("href", "/settings");
    expect(screen.getByText("alex@example.com")).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("logs out and redirects to /login from the Account menu", () => {
    render(<NavBar />);
    fireEvent.click(screen.getByRole("button", { name: /Account/i }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Log out/i }));

    expect(mockLogout).toHaveBeenCalledTimes(1);
    expect(mockPush).toHaveBeenCalledWith("/login");
  });
});
