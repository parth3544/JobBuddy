const AUTH_AND_COPILOT_STORAGE_KEYS = [
  "auth_token",
  "user_email",
  "copilot_enabled",
  "copilot_job",
  "copilot_tab_id",
  "copilot_prev_tab",
  "copilot_sdui_job",
  "copilot_stuck_at",
  "copilot_last_fill",
] as const;

export async function clearExtensionAuthStorage(): Promise<void> {
  await chrome.storage.local.remove([...AUTH_AND_COPILOT_STORAGE_KEYS]);
}

export async function logoutExtensionSession(): Promise<void> {
  await chrome.runtime.sendMessage({ type: "SET_COPILOT", enabled: false });
  await clearExtensionAuthStorage();
}
