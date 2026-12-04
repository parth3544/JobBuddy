const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env ?? {};

export const API_BASE = env.VITE_API_BASE || "http://localhost:8000";
export const APP_BASE = env.VITE_APP_BASE || "http://localhost:3000";
