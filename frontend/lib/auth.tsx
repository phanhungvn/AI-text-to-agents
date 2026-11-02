"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  getMe,
  logout as apiLogout,
  setCsrfToken,
  type Limits,
  type User,
} from "./api";

export type AuthStatus = "loading" | "anonymous" | "authenticated";

interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  limits: Limits;
  isAdmin: boolean;
  error: string | null;
  /** Re-reads GET /api/auth/me (also refreshes the CSRF token). */
  refresh: () => Promise<void>;
  /** POST /api/auth/logout then clears in-memory state. */
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [limits, setLimits] = useState<Limits>({});
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const refresh = useCallback(async () => {
    try {
      const me = await getMe();
      if (!mounted.current) return;
      setCsrfToken(me.csrf_token ?? null);
      setUser(me.user);
      setLimits(me.limits ?? {});
      setError(null);
      setStatus("authenticated");
    } catch (err) {
      if (!mounted.current) return;
      setCsrfToken(null);
      setUser(null);
      setLimits({});
      const status = (err as { status?: number }).status;
      setError(status === 401 ? null : "Không tải được thông tin tài khoản.");
      setStatus("anonymous");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const signOut = useCallback(async () => {
    try {
      await apiLogout();
    } catch {
      /* session cookie is cleared by the server; ignore transport errors */
    }
    setCsrfToken(null);
    setUser(null);
    setLimits({});
    setStatus("anonymous");
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      limits,
      isAdmin: user?.role === "admin",
      error,
      refresh,
      signOut,
    }),
    [error, limits, refresh, signOut, status, user],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
