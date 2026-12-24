"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react";
import Image from "next/image";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useDashboardData } from "@/components/dashboard/data-context";
import { useI18n } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";

type Point = [number, number];
type Tool = "none" | "entrance" | "zone" | "counter";
type Axis = "vertical" | "horizontal";
type EntryDirection =
  | "left-to-right"
  | "right-to-left"
  | "top-to-bottom"
  | "bottom-to-top";

interface SeatingZone {
  id: string;
  name: string;
  polygon: Point[];
}

interface CalibrationSettings {
  location_id: string;
  camera_id: string;
  device_index: number | null;
  entrance?: {
    axis: Axis;
    line: Point[];
    entry_direction: EntryDirection;
  };
  seating_zones?: SeatingZone[];
  counter_region?: Point[];
  updated_at?: string;
}

interface CameraPreview {
  location_id: string;
  camera_id: string;
  status: "healthy" | "reconnecting" | "offline";
  connected: boolean;
  frame_base64: string | null;
  last_frame_at: string | null;
  feedback: Record<string, unknown> | null;
}

interface CameraSource {
  location_id: string;
  camera_id: string;
  camera_name: string;
  source_type: "usb" | "dvr_nvr";
  device_index: number | null;
  recorder_name: string | null;
  channel_number: number | null;
  purpose: "entrance" | "seating" | "ai_sales";
  connection_status:
    | "healthy"
    | "reconnecting"
    | "offline"
    | "disabled"
    | "restart_required";
  enabled: boolean;
  last_frame_at: string | null;
}

interface CameraCalibrationRequest {
  cameraId?: string;
  locationId?: string;
}

function emptyCalibration(locationId: string, cameraId: string): CalibrationSettings {
  return {
    location_id: locationId,
    camera_id: cameraId,
    device_index: null,
  };
}

function cloneCalibration(settings: CalibrationSettings): CalibrationSettings {
  return JSON.parse(JSON.stringify(settings)) as CalibrationSettings;
}

function pointString(points: Point[]): string {
  return points.map(([x, y]) => `${x},${y}`).join(" ");
}

function orientation(first: Point, second: Point, third: Point): number {
  return (
    (second[0] - first[0]) * (third[1] - first[1])
    - (second[1] - first[1]) * (third[0] - first[0])
  );
}

function onSegment(point: Point, start: Point, end: Point): boolean {
  return (
    Math.abs(orientation(start, end, point)) <= 1e-9
    && Math.min(start[0], end[0]) <= point[0]
    && point[0] <= Math.max(start[0], end[0])
    && Math.min(start[1], end[1]) <= point[1]
    && point[1] <= Math.max(start[1], end[1])
  );
}

function segmentsIntersect(first: Point, second: Point, third: Point, fourth: Point): boolean {
  const firstOrientation = orientation(first, second, third);
  const secondOrientation = orientation(first, second, fourth);
  const thirdOrientation = orientation(third, fourth, first);
  const fourthOrientation = orientation(third, fourth, second);
  if (
    (firstOrientation > 0) !== (secondOrientation > 0)
    && (thirdOrientation > 0) !== (fourthOrientation > 0)
  ) {
    return true;
  }
  return (
    (Math.abs(firstOrientation) <= 1e-9 && onSegment(third, first, second))
    || (Math.abs(secondOrientation) <= 1e-9 && onSegment(fourth, first, second))
    || (Math.abs(thirdOrientation) <= 1e-9 && onSegment(first, third, fourth))
    || (Math.abs(fourthOrientation) <= 1e-9 && onSegment(second, third, fourth))
  );
}

function validPolygon(points: Point[]): boolean {
  if (points.length < 3 || new Set(points.map((point) => point.join(","))).size !== points.length) {
    return false;
  }
  let area = 0;
  for (let index = 0; index < points.length; index += 1) {
    const current = points[index];
    const next = points[(index + 1) % points.length];
    area += current[0] * next[1] - next[0] * current[1];
  }
  if (Math.abs(area) < 1e-9) return false;
  for (let first = 0; first < points.length; first += 1) {
    const firstStart = points[first];
    const firstEnd = points[(first + 1) % points.length];
    for (let second = first + 1; second < points.length; second += 1) {
      const secondStart = points[second];
      const secondEnd = points[(second + 1) % points.length];
      if (
        firstStart.join(",") === secondStart.join(",")
        || firstStart.join(",") === secondEnd.join(",")
        || firstEnd.join(",") === secondStart.join(",")
        || firstEnd.join(",") === secondEnd.join(",")
      ) {
        continue;
      }
      if (segmentsIntersect(firstStart, firstEnd, secondStart, secondEnd)) {
        return false;
      }
    }
  }
  return true;
}

function pointNear(point: Point, target: Point): boolean {
  return Math.hypot(point[0] - target[0], point[1] - target[1]) <= 0.025;
}

async function responseError(response: Response, fallback: string): Promise<Error> {
  try {
    const payload = (await response.json()) as { error?: string };
    if (typeof payload.error === "string") return new Error(payload.error);
  } catch {
    // Keep the localized fallback.
  }
  return new Error(fallback);
}

export function CameraCalibration() {
  const { locationId } = useDashboardData();
  const { locale, t } = useI18n();
  const svgRef = useRef<SVGSVGElement>(null);
  const [cameraId, setCameraId] = useState("camera-0");
  const [cameraOptions, setCameraOptions] = useState<string[]>([]);
  const [cameraSources, setCameraSources] = useState<CameraSource[]>([]);
  const [deviceIndex, setDeviceIndex] = useState("");
  const [draft, setDraft] = useState<CalibrationSettings>(
    emptyCalibration(locationId, "camera-0"),
  );
  const [saved, setSaved] = useState<CalibrationSettings>(
    emptyCalibration(locationId, "camera-0"),
  );
  const [tool, setTool] = useState<Tool>("none");
  const [draftPoints, setDraftPoints] = useState<Point[]>([]);
  const [dragTarget, setDragTarget] = useState<number | null>(null);
  const [axis, setAxis] = useState<Axis>("vertical");
  const [entryDirection, setEntryDirection] =
    useState<EntryDirection>("left-to-right");
  const [selectedZoneId, setSelectedZoneId] = useState("");
  const [zoneName, setZoneName] = useState("");
  const [preview, setPreview] = useState<CameraPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const loadSettings = useCallback(
    async (nextCameraId: string, signal?: AbortSignal) => {
      const cleanCameraId = nextCameraId.trim();
      if (!cleanCameraId) {
        setError(t("noCamera"));
        return;
      }
      try {
        const response = await fetch(
          `/api/camera-calibration?location_id=${encodeURIComponent(locationId)}&camera_id=${encodeURIComponent(cleanCameraId)}`,
          { signal },
        );
        if (!response.ok) {
          throw await responseError(response, t("calibrationLoadError"));
        }
        const payload = (await response.json()) as {
          calibration: CalibrationSettings | null;
        };
        if (signal?.aborted) return;
        const next = payload.calibration
          ? cloneCalibration(payload.calibration)
          : emptyCalibration(locationId, cleanCameraId);
        setDraft(next);
        setSaved(cloneCalibration(next));
        setDeviceIndex(
          next.device_index === null ? "" : String(next.device_index),
        );
        setSelectedZoneId(next.seating_zones?.[0]?.id ?? "");
        setZoneName(next.seating_zones?.[0]?.name ?? "");
        setError(null);
      } catch (caught) {
        if (signal?.aborted) return;
        setError(
          caught instanceof Error
            ? caught.message
            : t("calibrationLoadError"),
        );
      }
    },
    [locationId, t],
  );

  useEffect(() => {
    const controller = new AbortController();
    const loadLocation = async () => {
      try {
        const [response, camerasResponse] = await Promise.all([
          fetch(
          `/api/camera-calibration?location_id=${encodeURIComponent(locationId)}`,
          { signal: controller.signal },
          ),
          fetch(
            `/api/cameras?location_id=${encodeURIComponent(locationId)}`,
            { signal: controller.signal },
          ),
        ]);
        if (!response.ok) {
          throw await responseError(response, t("calibrationLoadError"));
        }
        if (!camerasResponse.ok) {
          throw await responseError(camerasResponse, t("calibrationLoadError"));
        }
        const payload = (await response.json()) as {
          calibrations: CalibrationSettings[];
        };
        const cameraPayload = (await camerasResponse.json()) as {
          cameras: CameraSource[];
        };
        if (controller.signal.aborted) return;
        const options = [...new Set([
          ...cameraPayload.cameras.map((item) => item.camera_id),
          ...payload.calibrations.map((item) => item.camera_id),
        ])];
        setCameraOptions(options);
        setCameraSources(cameraPayload.cameras);
        let requestedCamera: CameraCalibrationRequest | null = null;
        try {
          const value = window.sessionStorage.getItem("camera-calibrate");
          if (value) requestedCamera = JSON.parse(value) as CameraCalibrationRequest;
        } catch {
          requestedCamera = null;
        }
        if (requestedCamera?.locationId === locationId) {
          window.sessionStorage.removeItem("camera-calibrate");
        } else {
          requestedCamera = null;
        }
        const nextCameraId = (
          requestedCamera?.cameraId && options.includes(requestedCamera.cameraId)
            ? requestedCamera.cameraId
            : options[0]
        ) ?? "camera-0";
        setCameraId(nextCameraId);
        await loadSettings(nextCameraId, controller.signal);
      } catch (caught) {
        if (controller.signal.aborted) return;
        setError(
          caught instanceof Error
            ? caught.message
            : t("calibrationLoadError"),
        );
      }
    };
    void loadLocation();
    return () => controller.abort();
  }, [locationId, loadSettings, t]);

  const refreshPreview = useCallback(async () => {
    if (!cameraId.trim()) return;
    try {
      const response = await fetch(
        `/api/camera-calibration/preview?location_id=${encodeURIComponent(locationId)}&camera_id=${encodeURIComponent(cameraId.trim())}`,
      );
      if (!response.ok) return;
      const payload = (await response.json()) as { preview: CameraPreview };
      setPreview(payload.preview);
    } catch {
      setPreview(null);
    }
  }, [cameraId, locationId]);

  useEffect(() => {
    void Promise.resolve().then(() => refreshPreview());
    const interval = window.setInterval(() => void refreshPreview(), 2_000);
    return () => window.clearInterval(interval);
  }, [refreshPreview]);

  const normalizedPoint = useCallback(
    (event: ReactPointerEvent<SVGSVGElement>): Point => {
      const svg = svgRef.current;
      if (!svg) return [0, 0];
      const rect = svg.getBoundingClientRect();
      return [
        Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
        Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)),
      ];
    },
    [],
  );

  const startTool = (nextTool: Tool) => {
    setTool(nextTool);
    setError(null);
    setMessage(null);
    if (nextTool === "entrance") {
      const entrance = draft.entrance;
      setAxis(entrance?.axis ?? "vertical");
      setEntryDirection(entrance?.entry_direction ?? "left-to-right");
      setDraftPoints(entrance?.line ? entrance.line.map((point) => [...point]) : []);
    } else if (nextTool === "zone") {
      const selected = draft.seating_zones?.find(
        (zone) => zone.id === selectedZoneId,
      );
      setDraftPoints(selected ? selected.polygon.map((point) => [...point]) : []);
    } else if (nextTool === "counter") {
      setDraftPoints(
        draft.counter_region
          ? draft.counter_region.map((point) => [...point])
          : [],
      );
    }
  };

  const handlePointerDown = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (tool === "none") return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    const point = normalizedPoint(event);
    const target = draftPoints.findIndex((existing) => pointNear(point, existing));
    if (target >= 0) {
      setDragTarget(target);
      return;
    }
    if (tool === "entrance") {
      setDraftPoints((previous) =>
        previous.length < 2 ? [...previous, point] : [point],
      );
    } else {
      setDraftPoints((previous) => [...previous, point]);
    }
  };

  const handlePointerMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (dragTarget === null) return;
    event.preventDefault();
    const point = normalizedPoint(event);
    setDraftPoints((previous) =>
      previous.map((existing, index) =>
        index === dragTarget ? point : existing,
      ),
    );
  };

  const handlePointerUp = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    setDragTarget(null);
  };

  const finishDrawing = () => {
    if (tool === "entrance") {
      if (draftPoints.length !== 2) {
        setError(t("invalidLine"));
        return;
      }
      const [first, second] = draftPoints;
      const line: Point[] =
        axis === "vertical"
          ? [
              [(first[0] + second[0]) / 2, first[1]],
              [(first[0] + second[0]) / 2, second[1]],
            ]
          : [
              [first[0], (first[1] + second[1]) / 2],
              [second[0], (first[1] + second[1]) / 2],
            ];
      if (
        (axis === "vertical"
          ? Math.abs(line[0][1] - line[1][1])
          : Math.abs(line[0][0] - line[1][0])) < 0.05
      ) {
        setError(t("invalidLine"));
        return;
      }
      setDraft((previous) => ({
        ...previous,
        entrance: {
          axis,
          line,
          entry_direction: entryDirection,
        },
      }));
      setTool("none");
      setError(null);
      return;
    }
    if (!validPolygon(draftPoints)) {
      setError(t("invalidPolygon"));
      return;
    }
    if (tool === "counter") {
      setDraft((previous) => ({
        ...previous,
        counter_region: draftPoints,
      }));
    } else if (tool === "zone") {
      if (!selectedZoneId.trim() || !zoneName.trim()) {
        setError(t("noCamera"));
        return;
      }
      setDraft((previous) => ({
        ...previous,
        seating_zones: [
          ...(previous.seating_zones ?? []).filter(
            (zone) => zone.id !== selectedZoneId,
          ),
          {
            id: selectedZoneId,
            name: zoneName.trim(),
            polygon: draftPoints,
          },
        ],
      }));
    }
    setTool("none");
    setError(null);
  };

  const startNewZone = () => {
    const nextIndex =
      (draft.seating_zones?.length ?? 0) + 1;
    const nextId = `zone-${nextIndex}`;
    setSelectedZoneId(nextId);
    setZoneName(`${t("newZone")} ${nextIndex}`);
    setDraftPoints([]);
    setTool("zone");
  };

  const selectZone = (zoneId: string) => {
    const zone = draft.seating_zones?.find((item) => item.id === zoneId);
    setSelectedZoneId(zoneId);
    setZoneName(zone?.name ?? "");
    setDraftPoints(zone?.polygon.map((point) => [...point]) ?? []);
    setTool("zone");
  };

  const clearCurrent = () => {
    setDraft((previous) => {
      const next = cloneCalibration(previous);
      if (tool === "entrance") delete next.entrance;
      if (tool === "counter") delete next.counter_region;
      if (tool === "zone") {
        next.seating_zones = (next.seating_zones ?? []).filter(
          (zone) => zone.id !== selectedZoneId,
        );
      }
      return next;
    });
    setDraftPoints([]);
    setTool("none");
  };

  const save = async () => {
    const cleanCameraId = cameraId.trim();
    if (!cleanCameraId) {
      setError(t("noCamera"));
      return;
    }
    if (
      !draft.entrance
      && !draft.counter_region
      && !(draft.seating_zones?.length)
    ) {
      setError(t("calibrationError"));
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const payload = {
        ...draft,
        camera_id: cleanCameraId,
        location_id: locationId,
        device_index: selectedCamera?.source_type === "usb"
          ? selectedCamera.device_index
          : selectedCamera
            ? null
            : deviceIndex.trim() === ""
              ? null
              : Number(deviceIndex),
      };
      const response = await fetch("/api/camera-calibration", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        throw await responseError(response, t("calibrationError"));
      }
      const result = (await response.json()) as {
        calibration: CalibrationSettings;
      };
      setDraft(cloneCalibration(result.calibration));
      setSaved(cloneCalibration(result.calibration));
      setMessage(t("calibrationSaved"));
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : t("calibrationError"),
      );
    } finally {
      setBusy(false);
    }
  };

  const resetCalibration = async () => {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(
        `/api/camera-calibration?location_id=${encodeURIComponent(locationId)}&camera_id=${encodeURIComponent(cameraId.trim())}`,
        { method: "DELETE" },
      );
      if (!response.ok) {
        throw await responseError(response, t("calibrationError"));
      }
      const next = emptyCalibration(locationId, cameraId.trim());
      setDraft(next);
      setSaved(cloneCalibration(next));
      setMessage(t("calibrationDeleted"));
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : t("calibrationError"),
      );
    } finally {
      setBusy(false);
    }
  };

  const activeEntrance = tool === "entrance" ? draftPoints : draft.entrance?.line;
  const activeCounter = tool === "counter" ? draftPoints : draft.counter_region;
  const previewUrl = preview?.frame_base64
    ? `data:image/jpeg;base64,${preview.frame_base64}`
    : null;
  const feedback = useMemo(() => preview?.feedback ?? {}, [preview]);
  const selectedCamera = cameraSources.find(
    (camera) => camera.camera_id === cameraId && camera.location_id === locationId,
  );
  const cameraStatusText = (status: CameraSource["connection_status"]) => ({
    healthy: t("connected"),
    reconnecting: t("cameraReconnecting"),
    offline: t("offline"),
    disabled: t("cameraDisabled"),
    restart_required: t("cameraRestartRequired"),
  })[status];

  return (
    <section className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="rounded-xl border bg-card p-3 sm:p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-semibold">{t("cameraCalibration")}</h2>
            <p className="text-sm text-muted-foreground">
              {t("calibrationDescription")}
            </p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void refreshPreview()}
          >
            {t("refreshSnapshot")}
          </Button>
        </div>
        <div className="relative overflow-hidden rounded-lg border bg-muted">
          {previewUrl ? (
            <Image
              src={previewUrl}
              alt={t("cameraCalibration")}
              width={1280}
              height={720}
              unoptimized
              className="block h-auto w-full"
            />
          ) : (
            <div className="flex min-h-64 items-center justify-center p-6 text-center text-sm text-muted-foreground">
              {t("noPreview")}
            </div>
          )}
          <svg
            ref={svgRef}
            viewBox="0 0 1 1"
            preserveAspectRatio="none"
            className="absolute inset-0 size-full touch-none"
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
          >
            {draft.seating_zones?.map((zone) => (
              <polygon
                key={zone.id}
                points={pointString(
                  tool === "zone" && zone.id === selectedZoneId
                    ? draftPoints
                    : zone.polygon,
                )}
                fill={zone.id === selectedZoneId ? "rgba(37,99,235,.18)" : "rgba(16,185,129,.12)"}
                stroke={zone.id === selectedZoneId ? "#2563eb" : "#10b981"}
                strokeWidth="0.006"
                vectorEffect="non-scaling-stroke"
              />
            ))}
            {activeCounter && activeCounter.length >= 3 && (
              <polygon
                points={pointString(activeCounter)}
                fill="rgba(245,158,11,.16)"
                stroke="#f59e0b"
                strokeWidth="0.006"
                vectorEffect="non-scaling-stroke"
              />
            )}
            {activeEntrance && activeEntrance.length === 2 && (
              <line
                x1={activeEntrance[0][0]}
                y1={activeEntrance[0][1]}
                x2={activeEntrance[1][0]}
                y2={activeEntrance[1][1]}
                stroke="#ef4444"
                strokeWidth="0.008"
                vectorEffect="non-scaling-stroke"
              />
            )}
            {draftPoints.map((point, index) => (
              <circle
                key={`${point[0]}-${point[1]}-${index}`}
                cx={point[0]}
                cy={point[1]}
                r="0.012"
                fill="#ffffff"
                stroke="#111827"
                strokeWidth="0.004"
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </svg>
        </div>
        <p className="mt-2 text-xs text-muted-foreground">{t("drawingHelp")}</p>
      </div>

      <aside className="flex flex-col gap-4">
        <div className="rounded-xl border bg-card p-4">
          <div className="grid gap-3">
            <label className="grid gap-1 text-sm">
              <span>{t("cameraId")}</span>
              <select
                value={cameraId}
                onChange={(event) => {
                  setCameraId(event.target.value);
                  void loadSettings(event.target.value);
                }}
                className="h-9 rounded-md border bg-background px-3"
              >
                {cameraOptions.length === 0 && (
                  <option value="camera-0">camera-0</option>
                )}
                {cameraOptions.map((option) => (
                  <option key={option} value={option}>
                    {cameraSources.find((camera) => camera.camera_id === option)?.camera_name ?? option}
                    {" · "}
                    {option}
                  </option>
                ))}
              </select>
            </label>
            <Button
              type="button"
              variant="outline"
              onClick={() => void loadSettings(cameraId)}
            >
              {t("loadCalibration")}
            </Button>
          </div>
        </div>

        <div className="rounded-xl border bg-card p-4">
          {selectedCamera && (
            <div className="mb-4 border-b pb-4">
              <p className="font-medium">{selectedCamera.camera_name}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                {selectedCamera.source_type === "dvr_nvr"
                  ? `${t("dvrNvr")} · ${selectedCamera.recorder_name} · ${t("channelNumber")}: ${selectedCamera.channel_number}`
                  : `${t("usbCamera")} · ${t("usbDeviceIndex")}: ${selectedCamera.device_index}`}
              </p>
              <p className="mt-2 text-sm">
                {t("cameraStatus")}: {cameraStatusText(selectedCamera.connection_status)}
              </p>
            </div>
          )}
          <p className="text-sm font-medium">{t("cameraStatus")}</p>
          <div className="mt-2 flex items-center gap-2 text-sm">
            <span
              className={`size-2 rounded-full ${
                preview?.connected ? "bg-success" : "bg-destructive"
              }`}
            />
            {preview?.connected ? t("connected") : t("offline")}
          </div>
          <p className="mt-2 text-xs text-muted-foreground">
            {t("lastFrame")}:{" "}
            {preview?.last_frame_at
              ? formatDateTime(preview.last_frame_at, locale)
              : selectedCamera?.last_frame_at
                ? formatDateTime(selectedCamera.last_frame_at, locale)
                : t("noFrame")}
          </p>
          <p className="mt-3 text-sm font-medium">{t("countingFeedback")}</p>
          <div className="mt-2 grid grid-cols-2 gap-2 text-xs">
            <span>{t("entries")}: {String(feedback.entries ?? "—")}</span>
            <span>{t("exits")}: {String(feedback.exits ?? "—")}</span>
            <span>{t("occupancy")}: {String(feedback.occupancy ?? "—")}</span>
            <span>{t("crossingCount")}: {String(feedback.crossing_count ?? "—")}</span>
          </div>
        </div>

        <div className="rounded-xl border bg-card p-4">
          <div className="grid gap-2">
            <Button type="button" variant={tool === "entrance" ? "default" : "outline"} onClick={() => startTool("entrance")}>
              {t("entranceLine")}
            </Button>
            <Button type="button" variant={tool === "zone" ? "default" : "outline"} onClick={() => startTool("zone")}>
              {t("seatingZone")}
            </Button>
            <Button type="button" variant={tool === "counter" ? "default" : "outline"} onClick={() => startTool("counter")}>
              {t("counterRegion")}
            </Button>
          </div>
          {tool === "entrance" && (
            <div className="mt-3 grid gap-2">
              <label className="grid gap-1 text-sm">
                <span>{t("axis")}</span>
                <select
                  value={axis}
                  onChange={(event) => {
                    const next = event.target.value as Axis;
                    setAxis(next);
                    setEntryDirection(
                      next === "vertical" ? "left-to-right" : "top-to-bottom",
                    );
                  }}
                  className="h-9 rounded-md border bg-background px-3"
                >
                  <option value="vertical">{t("vertical")}</option>
                  <option value="horizontal">{t("horizontal")}</option>
                </select>
              </label>
              <label className="grid gap-1 text-sm">
                <span>{t("entryDirection")}</span>
                <select
                  value={entryDirection}
                  onChange={(event) =>
                    setEntryDirection(event.target.value as EntryDirection)
                  }
                  className="h-9 rounded-md border bg-background px-3"
                >
                  {(axis === "vertical"
                    ? ["left-to-right", "right-to-left"]
                    : ["top-to-bottom", "bottom-to-top"]
                  ).map((direction) => (
                    <option key={direction} value={direction}>
                      {t(
                        direction === "left-to-right"
                          ? "leftToRight"
                          : direction === "right-to-left"
                            ? "rightToLeft"
                            : direction === "top-to-bottom"
                              ? "topToBottom"
                              : "bottomToTop",
                      )}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
          {tool === "zone" && (
            <div className="mt-3 grid gap-2">
              <label className="grid gap-1 text-sm">
                <span>{t("zoneName")}</span>
                <Input
                  value={zoneName}
                  onChange={(event) => setZoneName(event.target.value)}
                />
              </label>
              <Button type="button" variant="outline" onClick={startNewZone}>
                {t("addZone")}
              </Button>
              {(draft.seating_zones ?? []).map((zone) => (
                <Button
                  key={zone.id}
                  type="button"
                  variant={selectedZoneId === zone.id ? "default" : "ghost"}
                  onClick={() => selectZone(zone.id)}
                >
                  {zone.name}
                </Button>
              ))}
            </div>
          )}
          {tool !== "none" && (
            <div className="mt-3 grid gap-2">
              <Button type="button" onClick={finishDrawing}>
                {t("finishDrawing")}
              </Button>
              <Button type="button" variant="outline" onClick={clearCurrent}>
                {t("clearCurrent")}
              </Button>
            </div>
          )}
        </div>

        {error && <p className="text-sm text-destructive">{error}</p>}
        {message && <p className="text-sm text-success">{message}</p>}
        <div className="grid gap-2">
          <Button type="button" disabled={busy} onClick={() => void save()}>
            {t("saveCalibration")}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setDraft(cloneCalibration(saved));
              setTool("none");
              setError(null);
            }}
          >
            {t("cancel")}
          </Button>
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setDraft(emptyCalibration(locationId, cameraId));
              setTool("none");
            }}
          >
            {t("resetAll")}
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={busy}
            onClick={() => void resetCalibration()}
          >
            {t("resetCalibration")}
          </Button>
        </div>
      </aside>
    </section>
  );
}
