"use client";

import { useCallback, useState } from "react";
import { responseError } from "@/lib/api-client";
import type { CafeSummary, CrossingEvent } from "./use-cafe-dashboard";

export function useTraffic(locationId: string, date: string) {
  const [summary, setSummary] = useState<CafeSummary | null>(null);
  const [events, setEvents] = useState<CrossingEvent[]>([]);

  const refreshSummary = useCallback(async (signal?: AbortSignal) => {
    const response = await fetch(
      `/api/summary?date=${encodeURIComponent(date)}&location_id=${encodeURIComponent(locationId)}`,
      { signal },
    );
    if (!response.ok) {
      throw await responseError(response, "Could not load the cafe report.");
    }
    const payload = (await response.json()) as CafeSummary;
    if (!signal?.aborted) setSummary(payload);
  }, [date, locationId]);

  const refreshEvents = useCallback(async (signal?: AbortSignal) => {
    const response = await fetch(
      `/api/events?limit=50&location_id=${encodeURIComponent(locationId)}`,
      { signal },
    );
    if (!response.ok) {
      throw await responseError(response, "Could not load recent crossings.");
    }
    const payload = (await response.json()) as { events: CrossingEvent[] };
    if (!signal?.aborted) setEvents(payload.events);
  }, [locationId]);

  return { summary, events, refreshSummary, refreshEvents };
}
