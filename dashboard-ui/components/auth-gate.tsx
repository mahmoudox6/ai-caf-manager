"use client";

import { FormEvent, ReactNode, useCallback, useEffect, useState } from "react";
import { useI18n } from "@/lib/i18n";
import { BrandLogo } from "@/components/brand-logo";

interface SessionStatus {
  authentication_required: boolean;
  authenticated: boolean;
}

export function AuthGate({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const [status, setStatus] = useState<SessionStatus | null>(null);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadSession = useCallback(async () => {
    const response = await fetch("/api/auth/session", { cache: "no-store" });
    if (!response.ok) throw new Error(t("unknownError"));
    setStatus((await response.json()) as SessionStatus);
  }, [t]);

  useEffect(() => {
    void Promise.resolve()
      .then(() => loadSession())
      .catch((caught: unknown) => {
        setError(caught instanceof Error ? caught.message : t("unknownError"));
      });
  }, [loadSession, t]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      if (!response.ok) {
        let message = t("unknownError");
        try {
          const payload = (await response.json()) as { error?: string };
          if (payload.error) message = payload.error;
        } catch {
          // Keep fallback message for non-JSON error responses.
        }
        throw new Error(message);
      }
      setPassword("");
      await loadSession();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("unknownError"));
    } finally {
      setBusy(false);
    }
  };

  if (!status) {
    return <main className="grid min-h-svh place-items-center p-4">{error ?? "…"}</main>;
  }
  if (!status.authentication_required || status.authenticated) return children;

  return (
    <main className="grid min-h-svh place-items-center p-4">
      <form
        onSubmit={(event) => void submit(event)}
        className="w-full max-w-sm space-y-4 rounded-xl border bg-card p-6 shadow-sm"
      >
        <BrandLogo className="mb-1" />
        <div>
          <h1 className="text-xl font-semibold">{t("signIn")}</h1>
          <p className="mt-1 text-sm text-muted-foreground">{t("signInRequired")}</p>
        </div>
        {error && (
          <p className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive" role="alert">
            {error}
          </p>
        )}
        <label className="grid gap-2 text-sm">
          {t("password")}
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            className="h-10 rounded-md border bg-background px-3"
            required
          />
        </label>
        <button
          type="submit"
          disabled={busy}
          className="h-10 w-full rounded-md bg-primary px-4 font-medium text-primary-foreground disabled:opacity-50"
        >
          {busy ? t("signingIn") : t("signInButton")}
        </button>
      </form>
    </main>
  );
}
