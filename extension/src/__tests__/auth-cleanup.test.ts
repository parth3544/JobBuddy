import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  clearExtensionAuthStorage,
  logoutExtensionSession,
} from "../lib/auth-cleanup";

describe("extension auth cleanup", () => {
  const removeMock = vi.fn().mockResolvedValue(undefined);
  const sendMessageMock = vi.fn().mockResolvedValue({ ok: true });

  beforeEach(() => {
    vi.clearAllMocks();
    (globalThis as unknown as { chrome: unknown }).chrome = {
      storage: { local: { remove: removeMock } },
      runtime: { sendMessage: sendMessageMock },
    };
  });

  it("clearExtensionAuthStorage removes auth_token, user_email, and copilot keys", async () => {
    await clearExtensionAuthStorage();
    expect(removeMock).toHaveBeenCalledTimes(1);
    const removedKeys = removeMock.mock.calls[0][0] as string[];
    expect(removedKeys).toEqual(
      expect.arrayContaining([
        "auth_token",
        "user_email",
        "copilot_enabled",
        "copilot_job",
        "copilot_tab_id",
        "copilot_prev_tab",
        "copilot_sdui_job",
        "copilot_stuck_at",
        "copilot_last_fill",
      ])
    );
  });

  it("logoutExtensionSession awaits SET_COPILOT false before removing storage keys", async () => {
    const order: string[] = [];
    sendMessageMock.mockImplementationOnce(async () => {
      order.push("sendMessage");
      return { ok: true };
    });
    removeMock.mockImplementationOnce(async () => {
      order.push("storage.remove");
    });

    await logoutExtensionSession();

    expect(sendMessageMock).toHaveBeenCalledWith({
      type: "SET_COPILOT",
      enabled: false,
    });
    expect(order).toEqual(["sendMessage", "storage.remove"]);
  });
});
