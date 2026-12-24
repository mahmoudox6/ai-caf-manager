"use client";

import { useCallback, useState } from "react";
import { responseError } from "@/lib/api-client";
import type { ZoneOccupancy } from "./use-cafe-dashboard";

export function useOccupancy(locationId: string) {
  const [zones, setZones] = useState<ZoneOccupancy[]>([]);

  const refreshZones = useCallback(async (signal?: AbortSignal) => {
    const response = await fetch(
      `/api/zones?location_id=${encodeURIComponent(locationId)}`,
      { signal },
    );
    if (!response.ok) {
      throw await responseError(response, "Could not load camera-zone occupancy.");
    }
    const payload = (await response.json()) as { zones: ZoneOccupancy[] };
    if (!signal?.aborted) setZones(payload.zones);
  }, [locationId]);

  const reconcile = useCallback(async (occupancy: number) => {
    const response = await fetch("/api/occupancy", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        occupancy,
        note: "Dashboard headcount reconciliation",
        location_id: locationId,
      }),
    });
    if (!response.ok) {
      throw await responseError(response, "Could not reconcile occupancy.");
    }
  }, [locationId]);

  return { zones, refreshZones, reconcile };
}
