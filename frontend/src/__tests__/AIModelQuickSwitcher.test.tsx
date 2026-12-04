import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { AIModelQuickSwitcher } from "@/components/AIModelQuickSwitcher";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    settings: {
      getLLM: vi.fn(),
      getModels: vi.fn(),
      saveLLM: vi.fn(),
    },
  },
}));

describe("AIModelQuickSwitcher", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows available models and switches model without touching API keys when configured", async () => {
    vi.mocked(api.settings.getLLM).mockResolvedValue({
      provider: "gemini",
      model_name: "gemini-2.5-flash",
      api_key_hint: "AIza...1234",
      embedding_capable: true,
    });
    vi.mocked(api.settings.getModels).mockResolvedValue({
      provider: "gemini",
      source: "live",
      models: [
        { id: "gemini-2.5-flash", label: "Gemini 2.5 Flash" },
        { id: "gemini-2.5-pro", label: "Gemini 2.5 Pro" },
      ],
    });
    vi.mocked(api.settings.saveLLM).mockResolvedValue({
      provider: "gemini",
      model_name: "gemini-2.5-pro",
      api_key_hint: "AIza...1234",
      embedding_capable: true,
    });

    render(<AIModelQuickSwitcher />);

    const select = await screen.findByLabelText(/active ai model/i);
    expect(select).toHaveValue("gemini-2.5-flash");
    expect(screen.getByRole("option", { name: /gemini 2.5 pro/i })).toBeInTheDocument();

    fireEvent.change(select, { target: { value: "gemini-2.5-pro" } });

    await waitFor(() => {
      expect(api.settings.saveLLM).toHaveBeenCalledWith("gemini", "", "gemini-2.5-pro");
    });
    expect(await screen.findByText(/model updated/i)).toBeInTheDocument();
  });

  it("shows available Gemini models and a Settings link when no API key is saved yet", async () => {
    vi.mocked(api.settings.getLLM).mockRejectedValue(new Error("404"));
    vi.mocked(api.settings.getModels).mockResolvedValue({
      provider: "gemini",
      source: "curated",
      models: [
        { id: "gemini-2.5-flash", label: "Gemini 2.5 Flash (Recommended)" },
        { id: "gemini-2.5-pro", label: "Gemini 2.5 Pro" },
      ],
    });

    render(<AIModelQuickSwitcher />);

    const select = await screen.findByLabelText(/active ai model/i);
    expect(select).toBeDisabled();
    expect(screen.getByRole("option", { name: /gemini 2.5 flash/i })).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /settings/i });
    expect(link).toHaveAttribute("href", "/settings");
  });
});
