"use client";
import { useState, useEffect, useCallback } from "react";

interface AuthState {
  token: string | null;
  email: string | null;
  isAuthenticated: boolean;
  login: (token: string, email: string) => void;
  logout: () => void;
}

export function useAuth(): AuthState {
  const [token, setToken] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);

  // Read from localStorage once the component mounts (client-side only)
  useEffect(() => {
    setToken(localStorage.getItem("auth_token"));
    setEmail(localStorage.getItem("user_email"));
  }, []);

  const login = useCallback((newToken: string, newEmail: string) => {
    localStorage.setItem("auth_token", newToken);
    localStorage.setItem("user_email", newEmail);
    setToken(newToken);
    setEmail(newEmail);
  }, []);

  const logout = useCallback(() => {
    localStorage.removeItem("auth_token");
    localStorage.removeItem("user_email");
    setToken(null);
    setEmail(null);
  }, []);

  return { token, email, isAuthenticated: !!token, login, logout };
}
