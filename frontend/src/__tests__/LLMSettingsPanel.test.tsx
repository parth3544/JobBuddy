import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { LLMSettingsPanel } from "@/components/settings/LLMSettingsPanel";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    settings: {
      getLLM: vi.fn(),
      getModels: vi.fn(),
      saveLLM: vi.fn(),
      addLLMKey: vi.fn(),
      deleteLLMKey: vi.fn(),
      testLLM: vi.fn(),
    },
  },
}));

const saved = {
  provider: "gemini",
  model_name: "gemini-2.5-flash",
  api_key_hint: "AIza...1234",
  api_key_hints: ["AIza...1234"],
  embedding_capable: true,
  model_warning: null,
};

describe("LLMSettingsPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.settings.getModels).mockResolvedValue({
      provider: "gemini",
      source: "live",
      models: [
        { id: "gemini-2.5-flash", label: "Gemini 2.5 Flash — free tier", free_tier: true },
        { id: "gemini-2.5-flash-lite", label: "Gemini 2.5 Flash-Lite — free tier", free_tier: true },
        { id: "gemini-2.5-pro", label: "Gemini 2.5 Pro", free_tier: false },
      ],
    });
  });

  it("keeps the add-key form closed until 'Add a key' is clicked, and closes it after saving", async () => {
    vi.mocked(api.settings.getLLM).mockResolvedValue(saved);
    vi.mocked(api.settings.addLLMKey).mockResolvedValue({ ...saved, api_key_hints: ["AIza...1234", "AIza...9999"] });

    render(<LLMSettingsPanel />);

    expect(await screen.findByText("AIza...1234")).toBeInTheDocument();
    expect(screen.queryByLabelText(/backup google gemini key/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Add a key" }));
    const input = screen.getByLabelText(/backup google gemini key/i);
    fireEvent.change(input, { target: { value: "AIzaNEWKEY" } });
    fireEvent.click(screen.getByRole("button", { name: "Save key" }));

    await waitFor(() => expect(api.settings.addLLMKey).toHaveBeenCalledWith("AIzaNEWKEY"));
    await waitFor(() => expect(screen.queryByLabelText(/backup google gemini key/i)).not.toBeInTheDocument());
    expect(screen.getByText("AIza...9999")).toBeInTheDocument();
  });

  it("changes the model from the dropdown, saves it, and tests it", async () => {
    vi.mocked(api.settings.getLLM).mockResolvedValue(saved);
    vi.mocked(api.settings.saveLLM).mockResolvedValue({ ...saved, model_name: "gemini-2.5-pro" });
    vi.mocked(api.settings.testLLM).mockResolvedValue({
      status: "model_unavailable",
      message: "gemini-2.5-pro is not available on your plan. Switched to gemini-2.5-flash, which works with your key.",
      model_name: "gemini-2.5-pro",
      suggested_model: "gemini-2.5-flash",
      switched_to: "gemini-2.5-flash",
      key_results: [{ key_hint: "AIza...1234", status: "model_unavailable" }],
    });

    render(<LLMSettingsPanel />);

    const select = await screen.findByLabelText("Model");
    await screen.findByRole("option", { name: /gemini 2.5 pro/i });
    fireEvent.change(select, { target: { value: "gemini-2.5-pro" } });

    await waitFor(() => expect(api.settings.saveLLM).toHaveBeenCalledWith("gemini", undefined, "gemini-2.5-pro"));
    await waitFor(() => expect(api.settings.testLLM).toHaveBeenCalledWith("gemini-2.5-pro"));
    expect(await screen.findByText(/not available on your plan/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Model")).toHaveValue("gemini-2.5-flash");
    expect(screen.getByText("Model not on plan")).toBeInTheDocument();
  });

  it("shows only an 'Add a key' button when nothing is saved", async () => {
    vi.mocked(api.settings.getLLM).mockRejectedValue(new Error("404"));
    render(<LLMSettingsPanel />);

    const btn = await screen.findByRole("button", { name: "Add a key" });
    expect(screen.queryByLabelText(/api key/i)).not.toBeInTheDocument();
    fireEvent.click(btn);
    expect(await screen.findByLabelText(/api keys/i)).toBeInTheDocument();
  });
});
