"use client";

import { useCallback, useState } from "react";
import { responseError } from "@/lib/api-client";
import type { CafeLocation } from "./use-cafe-dashboard";

interface OnboardingPayload {
  cafe_name?: string | null;
  owner_profile?: {
    owner_name?: string | null;
  } | null;
  settings?: {
    currency?: string | null;
  } | null;
  integrations?: Record<string, string>;
}

export function useLocations() {
  const [locations, setLocations] = useState<CafeLocation[]>([]);
  const [ownerName, setOwnerName] = useState("");
  const [cafeName, setCafeName] = useState("");
  const [currency, setCurrency] = useState("MAD");
  const [integrations, setIntegrations] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    if (signal?.aborted) return;
    setLoading(true);
    try {
      const [locationsResponse, onboardingResponse] = await Promise.all([
        fetch("/api/locations", { signal }),
        fetch("/api/onboarding", { signal }),
      ]);
      if (!locationsResponse.ok) {
        throw await responseError(locationsResponse, "Could not load cafe locations.");
      }
      if (!onboardingResponse.ok) {
        throw await responseError(onboardingResponse, "Could not load cafe profile.");
      }

      const locationPayload = (await locationsResponse.json()) as {
        locations: CafeLocation[];
      };
      const profile = (await onboardingResponse.json()) as OnboardingPayload;
      if (signal?.aborted) return;
      setLocations(locationPayload.locations);
      setOwnerName(profile.owner_profile?.owner_name?.trim() ?? "");
      setCafeName(profile.cafe_name?.trim() ?? "");
      setCurrency(profile.settings?.currency?.trim() || "MAD");
      setIntegrations(profile.integrations ?? {});
      setError(null);
    } catch (caught) {
      if (signal?.aborted) return;
      setError(caught instanceof Error ? caught.message : "Could not load cafe profile.");
      throw caught;
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  return {
    locations,
    ownerName,
    cafeName,
    currency,
    integrations,
    loading,
    error,
    refresh,
  };
}
