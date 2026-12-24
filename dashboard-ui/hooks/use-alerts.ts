"use client";

import { useCallback, useState } from "react";
import { responseError } from "@/lib/api-client";
import type { CafeAlert, CafeAlertSettings } from "./use-cafe-dashboard";

export function useAlerts(locationId: string, date: string) {
  const [alerts, setAlerts] = useState<CafeAlert[]>([]);
  const [alertSettings, setAlertSettings] = useState<CafeAlertSettings | null>(null);
  const [alertsLoading, setAlertsLoading] = useState(true);
  const [alertsError, setAlertsError] = useState<string | null>(null);

  const refreshAlerts = useCallback(async (signal?: AbortSignal) => {
    if (signal?.aborted) return;
    setAlertsLoading(true);
    try {
      const query = `location_id=${encodeURIComponent(locationId)}&date=${encodeURIComponent(date)}`;
      const [alertsResponse, settingsResponse] = await Promise.all([
        fetch(`/api/alerts?${query}`, { signal }),
        fetch(`/api/alerts/settings?location_id=${encodeURIComponent(locationId)}`, {
          signal,
        }),
      ]);
      if (!alertsResponse.ok) {
        throw await responseError(alertsResponse, "Could not load alerts.");
      }
      if (!settingsResponse.ok) {
        throw await responseError(settingsResponse, "Could not load alert settings.");
      }
      const alertsPayload = (await alertsResponse.json()) as {
        alerts: CafeAlert[];
      };
      const settingsPayload = (await settingsResponse.json()) as {
        settings: CafeAlertSettings;
      };
      if (signal?.aborted) return;
      setAlerts(alertsPayload.alerts);
      setAlertSettings(settingsPayload.settings);
      setAlertsError(null);
    } catch (caught) {
      if (signal?.aborted) return;
      const message = caught instanceof Error ? caught.message : "Could not load alerts.";
      setAlertsError(message);
      throw caught;
    } finally {
      if (!signal?.aborted) setAlertsLoading(false);
    }
  }, [date, locationId]);

  const acknowledgeAlert = useCallback(async (alertId: number) => {
    const response = await fetch(
      `/api/alerts/${encodeURIComponent(alertId)}/acknowledge`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ location_id: locationId }),
      },
    );
    if (!response.ok) {
      throw await responseError(response, "Could not acknowledge the alert.");
    }
    await refreshAlerts();
  }, [locationId, refreshAlerts]);

  const saveAlertSettings = useCallback(
    async (settings: Omit<CafeAlertSettings, "location_id" | "updated_at">) => {
      const response = await fetch("/api/alerts/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ location_id: locationId, settings }),
      });
      if (!response.ok) {
        throw await responseError(response, "Could not save alert settings.");
      }
      await refreshAlerts();
    },
    [locationId, refreshAlerts],
  );

  return {
    alerts,
    alertSettings,
    alertsLoading,
    alertsError,
    refreshAlerts,
    acknowledgeAlert,
    saveAlertSettings,
  };
}
