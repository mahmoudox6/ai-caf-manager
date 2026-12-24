"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { OnboardingFlow, type OnboardingState } from "@/components/onboarding-flow";
import { useI18n } from "@/lib/i18n";

export function OnboardingGate({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const [state, setState] = useState<OnboardingState | null>(null);
  const [bypassed, setBypassed] = useState(false);
  const [resumeRequested, setResumeRequested] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (cafeId?: string) => {
    const query = cafeId ? `?cafe_id=${encodeURIComponent(cafeId)}` : "";
    const response = await fetch(`/api/onboarding${query}`, {
      cache: "no-store",
    });
    let payload: (OnboardingState & { error?: string }) | null = null;
    try {
      payload = (await response.json()) as OnboardingState & {
        error?: string;
      };
    } catch {
      payload = null;
    }
    if (!response.ok || !payload) {
      throw new Error(payload?.error ?? t("onboardingError"));
    }
    if (payload.locations[0]?.location_id) {
      window.sessionStorage.setItem(
        "cafe-onboarding-location",
        payload.locations[0].location_id,
      );
    }
    setState(payload);
    setError(null);
    return payload;
  }, [t]);

  useEffect(() => {
    void Promise.resolve()
      .then(() => load())
      .then(() => {
        if (window.sessionStorage.getItem("cafe-onboarding-resume") === "1") {
          window.sessionStorage.removeItem("cafe-onboarding-resume");
          setResumeRequested(true);
        }
      })
      .catch((caught: unknown) => {
        setError(caught instanceof Error ? caught.message : t("onboardingError"));
      });
  }, [load, t]);

  if (error) {
    return (
      <main className="grid min-h-svh place-items-center p-4">
        <div className="w-full max-w-lg space-y-4 rounded-2xl border bg-card p-6">
          <p className="text-sm text-destructive" role="alert">{error}</p>
          <button
            type="button"
            className="h-10 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
            onClick={() => void load().catch((caught: unknown) => {
              setError(caught instanceof Error ? caught.message : t("onboardingError"));
            })}
          >
            {t("retry")}
          </button>
        </div>
      </main>
    );
  }

  if (!state) {
    return (
      <main className="grid min-h-svh place-items-center p-4 text-sm text-muted-foreground">
        {t("loading")}
      </main>
    );
  }
  if (state.completed || bypassed) return children;

  return (
    <OnboardingFlow
      state={state}
      resumeRequested={resumeRequested}
      onStateChange={setState}
      onContinueLater={() => setBypassed(true)}
      onComplete={() => {
        setState((previous) =>
          previous ? { ...previous, completed: true } : previous,
        );
      }}
      reload={load}
    />
  );
}
