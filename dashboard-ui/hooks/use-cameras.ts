"use client";

import { useCallback, useEffect, useState } from "react";
import { responseError } from "@/lib/api-client";

export type CameraSourceType = "usb" | "dvr_nvr";
export type CameraPurpose = "entrance" | "seating" | "ai_sales";

export interface CameraEntry {
  location_id: string;
  camera_id: string;
  camera_name: string;
  source_type: CameraSourceType;
  device_index: number | null;
  recorder_name: string | null;
  channel_number: number | null;
  source_configured: boolean;
  purpose: CameraPurpose;
  enabled: boolean;
  connection_status:
    | "healthy"
    | "reconnecting"
    | "offline"
    | "disabled"
    | "restart_required";
  last_frame_at: string | null;
}

export interface CameraPreview {
  status: string;
  connected: boolean;
  frame_base64: string | null;
  last_frame_at: string | null;
}

export function useCameras(
  locationId: string,
  intervalMs = 15000,
  loadErrorMessage = "Could not load camera status.",
) {
  const [cameras, setCameras] = useState<CameraEntry[]>([]);
  const [previews, setPreviews] = useState<Record<string, CameraPreview>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await fetch(
        `/api/cameras?location_id=${encodeURIComponent(locationId)}`,
        { cache: "no-store", signal },
      );
      if (!response.ok) {
        throw await responseError(response, loadErrorMessage);
      }
      const payload = (await response.json()) as { cameras: CameraEntry[] };
      if (signal?.aborted) return;
      setCameras(payload.cameras);

      const nextPreviews: Record<string, CameraPreview> = {};
      await Promise.all(payload.cameras.map(async (camera) => {
        try {
          const previewResponse = await fetch(
            `/api/camera-calibration/preview?location_id=${encodeURIComponent(locationId)}&camera_id=${encodeURIComponent(camera.camera_id)}`,
            { cache: "no-store", signal },
          );
          if (!previewResponse.ok) return;
          const previewPayload = (await previewResponse.json()) as {
            preview: CameraPreview;
          };
          nextPreviews[camera.camera_id] = previewPayload.preview;
        } catch {
          if (signal?.aborted) return;
        }
      }));
      if (signal?.aborted) return;
      setPreviews(nextPreviews);
      setError(null);
    } catch (caught) {
      if (signal?.aborted) return;
      setError(caught instanceof Error ? caught.message : loadErrorMessage);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [locationId, loadErrorMessage]);

  useEffect(() => {
    const controller = new AbortController();
    const initialLoad = window.setTimeout(() => void refresh(controller.signal), 0);
    const interval = window.setInterval(
      () => void refresh(controller.signal),
      intervalMs,
    );
    return () => {
      controller.abort();
      window.clearTimeout(initialLoad);
      window.clearInterval(interval);
    };
  }, [intervalMs, refresh]);

  return { cameras, previews, loading, error, refresh };
}
