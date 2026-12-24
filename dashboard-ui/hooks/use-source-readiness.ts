"use client";

import { useEffect, useState } from "react";

export interface SourceReadiness {
  entrance_camera: boolean;
  seating_zones: boolean;
  ai_sales_cameras: boolean;
  pos: boolean;
  product_catalog: boolean;
  ai_sales_monitor: boolean;
  ai_assistant: boolean;
  automatic_alerts: boolean;
  ai_accuracy_dashboard: boolean;
  occupancy_data: boolean;
  traffic_data: boolean;
  ai_sales_data: boolean;
}

interface ReadinessState {
  location_id: string;
  readiness: SourceReadiness;
}

export function useSourceReadiness(locationId: string) {
  const [result, setResult] = useState<ReadinessState | null>(null);
  const [errorResult, setErrorResult] = useState<{
    location_id: string;
    message: string;
  } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const load = () => {
      void Promise.resolve()
        .then(() =>
          fetch(
            `/api/source-readiness?location_id=${encodeURIComponent(locationId)}`,
            { cache: "no-store", signal: controller.signal },
          ),
        )
        .then(async (response) => {
          const payload = (await response.json()) as {
            source_readiness?: SourceReadiness;
            error?: string;
          };
          if (!response.ok || !payload.source_readiness) {
            throw new Error(payload.error ?? "Unable to load source status");
          }
          if (!controller.signal.aborted) {
            setResult({
              location_id: locationId,
              readiness: payload.source_readiness,
            });
            setErrorResult(null);
          }
        })
        .catch((caught: unknown) => {
          if (!controller.signal.aborted) {
            setErrorResult({
              location_id: locationId,
              message: caught instanceof Error
                ? caught.message
                : "Unable to load source status",
            });
          }
        });
    };
    load();
    const interval = window.setInterval(load, 30000);
    window.addEventListener("focus", load);
    return () => {
      controller.abort();
      window.clearInterval(interval);
      window.removeEventListener("focus", load);
    };
  }, [locationId]);

  return {
    readiness: result?.location_id === locationId ? result.readiness : null,
    error: errorResult?.location_id === locationId
      ? errorResult.message
      : null,
    loading: result?.location_id !== locationId
      && errorResult?.location_id !== locationId,
  };
}
