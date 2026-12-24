"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

interface AdminSessionState {
  configured: boolean | null;
  authenticated: boolean;
  loading: boolean;
  error: string | null;
  setAuthenticated: (authenticated: boolean) => void;
  refresh: () => Promise<void>;
}

const AdminSessionContext = createContext<AdminSessionState | null>(null);

interface AdminSessionPayload {
  configured?: boolean;
  authenticated?: boolean;
  error?: string;
}

async function fetchAdminSession(signal?: AbortSignal): Promise<AdminSessionPayload> {
  const response = await fetch("/api/auth/admin/session", {
    cache: "no-store",
    signal,
  });
  const payload = (await response.json()) as AdminSessionPayload;
  if (!response.ok) {
    throw new Error(payload.error ?? `Request failed (${response.status})`);
  }
  return payload;
}

export function AdminSessionProvider({ children }: { children: ReactNode }) {
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [authenticated, setAuthenticated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const payload = await fetchAdminSession();
      setConfigured(payload.configured === true);
      setAuthenticated(payload.authenticated === true);
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Admin session check failed.";
      setError(message);
      throw caught;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void fetchAdminSession(controller.signal)
      .then((payload) => {
        setConfigured(payload.configured === true);
        setAuthenticated(payload.authenticated === true);
        setError(null);
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : "Admin session check failed.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, []);

  return (
    <AdminSessionContext.Provider
      value={{
        configured,
        authenticated,
        loading,
        error,
        setAuthenticated,
        refresh,
      }}
    >
      {children}
    </AdminSessionContext.Provider>
  );
}

export function useAdminSession() {
  const context = useContext(AdminSessionContext);
  if (!context) {
    throw new Error("useAdminSession must be used within AdminSessionProvider.");
  }
  return context;
}
