"use client";

import {
  ChangeEvent,
  FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { HugeiconsIcon } from "@hugeicons/react";
import {
  ArtificialIntelligence01Icon,
  Camera01Icon,
  PauseIcon,
  PlayIcon,
  Upload01Icon,
} from "@hugeicons/core-free-icons";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useDashboardData } from "@/components/dashboard/data-context";
import { useI18n } from "@/lib/i18n";
import { formatNumber } from "@/lib/format";

interface CatalogProduct {
  product_id: string;
  name: string;
  category: string;
  unit_price_cents: number;
  active: boolean;
  reference_images: string[];
}

interface CameraOption {
  camera_id: string;
  camera_name: string;
  purpose: "entrance" | "seating" | "ai_sales";
  enabled: boolean;
}

interface AiSalesEvent {
  id: number;
  camera_id: string;
  event_type: "counter_exit" | "counter_return";
  observed_at: string;
  product_id: string | null;
  product_name: string | null;
  quantity: number;
  unit_price_cents: number;
  confidence: number;
  needs_review: boolean;
  review_status: "pending" | "confirmed" | "rejected";
}

interface AiSalesReport {
  date: string;
  location_id: string;
  monitoring_status: "active" | "paused" | "offline";
  configured: boolean;
  llm_configured: boolean;
  camera_1: string | null;
  camera_2: string | null;
  roi_1: number[][];
  roi_2: number[][];
  session: {
    id: number;
    status: "active" | "paused" | "offline";
  } | null;
  camera_health: Array<{
    camera_id: string;
    status: "healthy" | "reconnecting" | "offline";
    updated_at: string | null;
  }>;
  catalog: CatalogProduct[];
  kpis: {
    detected_products: number;
    confirmed_sales: number | null;
    estimated_revenue_cents: number;
    most_sold_product: string | null;
    review_items: number;
  };
  hourly: Array<{ hour: string; detected: number; returned: number }>;
  product_breakdown: Array<{
    product_id: string | null;
    product_name: string;
    category: string;
    quantity_detected: number;
    quantity_returned: number;
    net_quantity: number;
    unit_price_cents: number;
    total_cents: number;
    confidence: number;
  }>;
  events: AiSalesEvent[];
  pos_available: boolean;
}

async function responseError(response: Response, fallback: string): Promise<Error> {
  let message = fallback;
  try {
    const payload = (await response.json()) as { error?: string };
    if (typeof payload.error === "string") message = payload.error;
  } catch {
    // Keep the fallback message for non-JSON responses.
  }
  return new Error(message);
}

function formatAmount(cents: number, locale: string): string {
  return formatNumber(cents / 100, locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function parseRoi(value: string): number[][] {
  const parsed = JSON.parse(value) as unknown;
  if (
    !Array.isArray(parsed)
    || parsed.length < 3
    || parsed.some(
      (point) =>
        !Array.isArray(point)
        || point.length !== 2
        || point.some(
          (coordinate) =>
            typeof coordinate !== "number"
            || coordinate < 0
            || coordinate > 1,
        ),
    )
  ) {
    throw new Error("ROI must be a normalized [x, y] polygon");
  }
  return parsed as number[][];
}

export function AiSalesMonitor() {
  const { date, locationId } = useDashboardData();
  const { locale, t } = useI18n();
  const [report, setReport] = useState<AiSalesReport | null>(null);
  const [catalog, setCatalog] = useState<CatalogProduct[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [camera1, setCamera1] = useState("camera-1");
  const [camera2, setCamera2] = useState("camera-2");
  const [cameraOptions, setCameraOptions] = useState<CameraOption[]>([]);
  const [roi1, setRoi1] = useState("[]");
  const [roi2, setRoi2] = useState("[]");
  const [reviewProducts, setReviewProducts] = useState<Record<number, string>>(
    {},
  );
  const [reviewQuantities, setReviewQuantities] = useState<
    Record<number, string>
  >({});

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const [reportResponse, catalogResponse, camerasResponse] = await Promise.all([
        fetch(
          `/api/ai-sales/report?date=${encodeURIComponent(date)}&location_id=${encodeURIComponent(locationId)}`,
          { signal },
        ),
        fetch(
          `/api/ai-sales/catalog?location_id=${encodeURIComponent(locationId)}`,
          { signal },
        ),
        fetch(
          `/api/cameras?location_id=${encodeURIComponent(locationId)}`,
          { signal },
        ),
      ]);
      if (!reportResponse.ok) {
        throw await responseError(reportResponse, t("aiSalesLoadError"));
      }
      if (!catalogResponse.ok) {
        throw await responseError(catalogResponse, t("aiSalesLoadError"));
      }
      if (!camerasResponse.ok) {
        throw await responseError(camerasResponse, t("aiSalesLoadError"));
      }
      const [nextReport, catalogPayload, camerasPayload] = await Promise.all([
        reportResponse.json() as Promise<AiSalesReport>,
        catalogResponse.json() as Promise<{ products: CatalogProduct[] }>,
        camerasResponse.json() as Promise<{ cameras: CameraOption[] }>,
      ]);
      if (signal?.aborted) return;
      setReport(nextReport);
      setCatalog(
        catalogPayload.products.filter((product) => product.active),
      );
      const aiSalesCameras = camerasPayload.cameras.filter(
        (camera) => camera.enabled && camera.purpose === "ai_sales",
      );
      setCameraOptions(aiSalesCameras);
      setCamera1(nextReport.camera_1 ?? aiSalesCameras[0]?.camera_id ?? "camera-1");
      setCamera2(
        nextReport.camera_2
        ?? aiSalesCameras[1]?.camera_id
        ?? aiSalesCameras[0]?.camera_id
        ?? "camera-2",
      );
      setRoi1(JSON.stringify(nextReport.roi_1));
      setRoi2(JSON.stringify(nextReport.roi_2));
      setError(null);
    } catch (caught) {
      if (signal?.aborted) return;
      setError(caught instanceof Error ? caught.message : t("aiSalesLoadError"));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [date, locationId, t]);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.resolve().then(() => load(controller.signal));
    return () => controller.abort();
  }, [load]);

  const saveConfig = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const response = await fetch("/api/ai-sales/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          location_id: locationId,
          camera_1_id: camera1,
          camera_2_id: camera2,
          roi_1: parseRoi(roi1),
          roi_2: parseRoi(roi2),
        }),
      });
      if (!response.ok) {
        throw await responseError(response, t("aiSalesConfigError"));
      }
      await load();
      setMessage(t("saveCameraConfig"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("aiSalesConfigError"));
    } finally {
      setBusy(false);
    }
  };

  const setMonitoring = async (action: "start" | "pause") => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const response = await fetch(`/api/ai-sales/monitor/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          location_id: locationId,
          date,
        }),
      });
      if (!response.ok) {
        throw await responseError(response, t("aiSalesActionError"));
      }
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("aiSalesActionError"));
    } finally {
      setBusy(false);
    }
  };

  const importCatalog = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const parsed = JSON.parse(await file.text()) as unknown;
      const products = Array.isArray(parsed)
        ? parsed
        : typeof parsed === "object" && parsed !== null && "products" in parsed
          ? (parsed as { products: unknown }).products
          : null;
      if (!Array.isArray(products)) {
        throw new Error(t("aiSalesCatalogError"));
      }
      const response = await fetch("/api/ai-sales/catalog/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ location_id: locationId, products }),
      });
      if (!response.ok) {
        throw await responseError(response, t("aiSalesCatalogError"));
      }
      await load();
      setMessage(t("catalogImported"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("aiSalesCatalogError"));
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  };

  const reviewEvent = async (
    eventId: number,
    reviewStatus: "confirmed" | "rejected",
  ) => {
    setBusy(true);
    setError(null);
    try {
      const quantity = Number(reviewQuantities[eventId] ?? "1");
      const response = await fetch("/api/ai-sales/review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          location_id: locationId,
          event_id: eventId,
          review_status: reviewStatus,
          product_id:
            reviewStatus === "confirmed"
              ? reviewProducts[eventId] || undefined
              : undefined,
          quantity:
            reviewStatus === "confirmed" && Number.isSafeInteger(quantity)
              ? quantity
              : undefined,
        }),
      });
      if (!response.ok) {
        throw await responseError(response, t("aiSalesActionError"));
      }
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("aiSalesActionError"));
    } finally {
      setBusy(false);
    }
  };

  const reviewEvents = useMemo(
    () => report?.events.filter((event) => event.needs_review) ?? [],
    [report],
  );
  const activityHasData = useMemo(
    () =>
      report?.hourly.some(
        (hour) => hour.detected > 0 || hour.returned > 0,
      ) ?? false,
    [report],
  );

  if (loading) {
    return (
      <section className="rounded-xl border bg-card p-6 text-sm text-muted-foreground">
        {t("loading")}
      </section>
    );
  }

  return (
    <section id="ai-sales" className="space-y-6">
      {error && (
        <p
          className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
          role="alert"
        >
          {error}
        </p>
      )}
      {message && (
        <p
          className="rounded-lg border border-success/30 bg-success/5 px-4 py-3 text-sm text-success"
          role="status"
        >
          {message}
        </p>
      )}

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(280px,0.65fr)]">
        <form
          onSubmit={saveConfig}
          className="rounded-xl border bg-card p-5 sm:p-6"
        >
          <div className="flex items-center gap-4">
            <span className="flex size-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <HugeiconsIcon icon={Camera01Icon} className="size-5" />
            </span>
            <div>
              <h2 className="font-semibold">{t("aiSalesMonitor")}</h2>
              <p className="text-sm text-muted-foreground">
                {t("aiSalesMonitorDescription")}
              </p>
            </div>
          </div>
          <div className="mt-6 grid gap-x-5 gap-y-6 sm:grid-cols-2">
            <label className="grid gap-2 text-sm">
              {t("camera1")}
              <select
                value={camera1}
                onChange={(event) => setCamera1(event.target.value)}
                className="h-10 rounded-md border bg-background px-3"
              >
                {(cameraOptions.length > 0
                  ? cameraOptions
                  : [
                      { camera_id: "camera-1", camera_name: t("camera1"), purpose: "ai_sales" as const, enabled: true },
                      { camera_id: "camera-2", camera_name: t("camera2"), purpose: "ai_sales" as const, enabled: true },
                    ]
                ).map((camera) => (
                  <option key={camera.camera_id} value={camera.camera_id}>
                    {camera.camera_name} · {camera.camera_id}
                  </option>
                ))}
              </select>
            </label>
            <label className="grid gap-2 text-sm">
              {t("camera2")}
              <select
                value={camera2}
                onChange={(event) => setCamera2(event.target.value)}
                className="h-10 rounded-md border bg-background px-3"
              >
                {(cameraOptions.length > 0
                  ? cameraOptions
                  : [
                      { camera_id: "camera-1", camera_name: t("camera1"), purpose: "ai_sales" as const, enabled: true },
                      { camera_id: "camera-2", camera_name: t("camera2"), purpose: "ai_sales" as const, enabled: true },
                    ]
                ).map((camera) => (
                  <option key={camera.camera_id} value={camera.camera_id}>
                    {camera.camera_name} · {camera.camera_id}
                  </option>
                ))}
              </select>
            </label>
            <label className="grid gap-2 text-sm">
              {t("counterRegion")} · {t("camera1")}
              <textarea
                value={roi1}
                onChange={(event) => setRoi1(event.target.value)}
                className="min-h-24 rounded-md border bg-background px-3 py-2 font-mono text-xs"
                aria-describedby="roi-help"
              />
            </label>
            <label className="grid gap-2 text-sm">
              {t("counterRegion")} · {t("camera2")}
              <textarea
                value={roi2}
                onChange={(event) => setRoi2(event.target.value)}
                className="min-h-24 rounded-md border bg-background px-3 py-2 font-mono text-xs"
                aria-describedby="roi-help"
              />
            </label>
          </div>
          <p id="roi-help" className="mt-3 text-xs text-muted-foreground">
            {t("counterRegionHelp")}
          </p>
          <Button type="submit" className="mt-5" disabled={busy}>
            {t("saveCameraConfig")}
          </Button>
        </form>

        <div className="rounded-xl border bg-card p-5 sm:p-6">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-sm text-muted-foreground">{t("reviewStatus")}</p>
              <p className="mt-1 text-xl font-semibold">
                {report?.monitoring_status === "active"
                  ? t("monitoringActive")
                  : report?.monitoring_status === "paused"
                    ? t("monitoringPaused")
                    : t("monitoringOffline")}
              </p>
            </div>
            <span
              className={`size-2.5 rounded-full ${
                report?.monitoring_status === "active"
                  ? "bg-success"
                  : report?.monitoring_status === "paused"
                    ? "bg-warning"
                    : "bg-muted-foreground"
              }`}
              aria-hidden="true"
            />
          </div>
          <div className="mt-6 flex flex-wrap gap-3">
            <Button
              type="button"
              onClick={() => void setMonitoring("start")}
              disabled={busy || !report?.configured}
            >
              <HugeiconsIcon icon={PlayIcon} className="size-4" />
              {t("startMonitoring")}
            </Button>
            <Button
              type="button"
              variant="outline"
              onClick={() => void setMonitoring("pause")}
              disabled={busy}
            >
              <HugeiconsIcon icon={PauseIcon} className="size-4" />
              {t("pauseMonitoring")}
            </Button>
          </div>
          <div className="mt-6 grid gap-3 sm:grid-cols-2">
            {[
              report?.camera_1 ?? "camera-1",
              report?.camera_2 ?? "camera-2",
            ].map((cameraId) => {
              const health = report?.camera_health.find(
                (item) => item.camera_id === cameraId,
              );
              const status = health?.status ?? "offline";
              return (
                <div
                  key={cameraId}
                  className="flex items-center justify-between gap-3 rounded-lg border bg-background/60 px-3 py-2"
                >
                  <span className="text-sm font-medium">{cameraId}</span>
                  <span
                    className={`inline-flex items-center gap-1.5 text-xs ${
                      status === "healthy"
                        ? "text-success"
                        : status === "reconnecting"
                          ? "text-warning"
                          : "text-muted-foreground"
                    }`}
                  >
                    <span
                      aria-hidden="true"
                      className={`size-1.5 rounded-full ${
                        status === "healthy"
                          ? "bg-success"
                          : status === "reconnecting"
                            ? "bg-warning"
                            : "bg-muted-foreground"
                      }`}
                    />
                    {status === "healthy"
                      ? t("monitoringActive")
                      : status === "reconnecting"
                        ? t("modelConnecting")
                        : t("monitoringOffline")}
                  </span>
                </div>
              );
            })}
          </div>
          <p className="mt-4 text-sm text-muted-foreground">
            {t("previewUnavailable")}
          </p>
          {!report?.llm_configured && (
            <p className="mt-2 text-sm text-warning">{t("llmUnavailable")}</p>
          )}
        </div>
      </div>

      <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
        {[
          {
            label: t("detectedProducts"),
            value: formatNumber(report?.kpis.detected_products ?? 0, locale),
          },
          {
            label: t("confirmedSales"),
            value:
              report?.kpis.confirmed_sales === null
                ? t("posNotAvailable")
                : formatNumber(report?.kpis.confirmed_sales ?? 0, locale),
          },
          {
            label: t("estimatedRevenue"),
            value: `${formatAmount(report?.kpis.estimated_revenue_cents ?? 0, locale)} ${t("madCurrency")}`,
          },
          {
            label: t("mostSoldProduct"),
            value: report?.kpis.most_sold_product ?? "—",
          },
          {
            label: t("reviewItems"),
            value: formatNumber(report?.kpis.review_items ?? 0, locale),
          },
        ].map((card) => (
          <div key={card.label} className="rounded-xl border bg-card p-4">
            <dt className="text-sm text-muted-foreground">{card.label}</dt>
            <dd className="mt-3 break-words text-2xl font-semibold tabular-nums">
              {card.value}
            </dd>
          </div>
        ))}
      </dl>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="rounded-xl border bg-card p-4 sm:p-5">
          <h2 className="font-semibold">{t("activityChart")}</h2>
          {activityHasData ? (
            <div className="mt-4 h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={report?.hourly ?? []}>
                  <CartesianGrid stroke="var(--border)" vertical={false} />
                  <XAxis
                    dataKey="hour"
                    axisLine={false}
                    tickLine={false}
                    tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                  />
                  <YAxis
                    allowDecimals={false}
                    axisLine={false}
                    tickLine={false}
                    tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                  />
                  <Tooltip />
                  <Bar
                    dataKey="detected"
                    fill="var(--primary)"
                    radius={[4, 4, 0, 0]}
                  />
                  <Bar
                    dataKey="returned"
                    fill="var(--chart-2)"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="mt-4 rounded-md border border-dashed p-6 text-center text-sm text-muted-foreground">
              {t("noActivity")}
            </p>
          )}
        </div>

        <div className="rounded-xl border bg-card p-4 sm:p-5">
          <div className="flex items-center gap-3">
            <span className="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <HugeiconsIcon icon={Upload01Icon} className="size-4" />
            </span>
            <div>
              <h2 className="font-semibold">{t("importCatalog")}</h2>
              <p className="text-xs text-muted-foreground">
                {t("catalogDescription")}
              </p>
            </div>
          </div>
          <Input
            type="file"
            accept=".json,application/json"
            onChange={(event) => void importCatalog(event)}
            disabled={busy}
            className="mt-4"
          />
          <p className="mt-3 break-words font-mono text-[11px] leading-5 text-muted-foreground">
            {t("catalogFormat")}
          </p>
          <div className="mt-4 border-t pt-4">
            <p className="text-sm font-medium">{t("productsTracked")}</p>
            {catalog.length ? (
              <ul className="mt-2 space-y-2 text-sm">
                {catalog.map((product) => (
                  <li
                    key={product.product_id}
                    className="flex items-center justify-between gap-3"
                  >
                    <span className="min-w-0 truncate">{product.name}</span>
                    <span className="shrink-0 tabular-nums text-muted-foreground">
                      {formatAmount(product.unit_price_cents, locale)}{" "}
                      {t("madCurrency")}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-sm text-muted-foreground">
                {t("noCatalog")}
              </p>
            )}
          </div>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border bg-card">
        <div className="border-b px-4 py-4">
          <h2 className="font-semibold">{t("productBreakdown")}</h2>
        </div>
        {report?.product_breakdown.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="border-b text-muted-foreground">
                <tr>
                  <th className="px-4 py-3 text-start">{t("productName")}</th>
                  <th className="px-4 py-3 text-end">{t("quantityDetected")}</th>
                  <th className="px-4 py-3 text-end">{t("quantityReturned")}</th>
                  <th className="px-4 py-3 text-end">{t("netQuantity")}</th>
                  <th className="px-4 py-3 text-end">{t("unitPrice")}</th>
                  <th className="px-4 py-3 text-end">{t("totalAmount")}</th>
                  <th className="px-4 py-3 text-end">{t("confidence")}</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {report.product_breakdown.map((product) => (
                  <tr key={product.product_id ?? product.product_name}>
                    <td className="px-4 py-3">
                      <p className="font-medium">{product.product_name}</p>
                      <p className="text-xs text-muted-foreground">
                        {product.category}
                      </p>
                    </td>
                    <td className="px-4 py-3 text-end tabular-nums">
                      {formatNumber(product.quantity_detected, locale)}
                    </td>
                    <td className="px-4 py-3 text-end tabular-nums">
                      {formatNumber(product.quantity_returned, locale)}
                    </td>
                    <td className="px-4 py-3 text-end tabular-nums">
                      {formatNumber(product.net_quantity, locale)}
                    </td>
                    <td className="px-4 py-3 text-end tabular-nums">
                      {formatAmount(product.unit_price_cents, locale)}{" "}
                      {t("madCurrency")}
                    </td>
                    <td className="px-4 py-3 text-end tabular-nums">
                      {formatAmount(product.total_cents, locale)}{" "}
                      {t("madCurrency")}
                    </td>
                    <td className="px-4 py-3 text-end tabular-nums">
                      {formatNumber(product.confidence * 100, locale, {
                        maximumFractionDigits: 0,
                      })}
                      %
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="p-6 text-center text-sm text-muted-foreground">
            {t("noActivity")}
          </p>
        )}
      </div>

      <div className="rounded-xl border bg-card p-4 sm:p-5">
        <div className="flex items-center gap-3">
          <span className="flex size-9 items-center justify-center rounded-lg bg-warning/10 text-warning">
            <HugeiconsIcon icon={ArtificialIntelligence01Icon} className="size-4" />
          </span>
          <h2 className="font-semibold">{t("reviewItems")}</h2>
        </div>
        {reviewEvents.length ? (
          <div className="mt-4 divide-y">
            {reviewEvents.map((event) => (
              <div
                key={event.id}
                className="grid gap-3 py-4 sm:grid-cols-[minmax(0,1fr)_12rem_8rem_auto]"
              >
                <div>
                  <p className="font-medium">
                    {event.product_name ?? t("reviewEvent")}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {event.camera_id} · {event.observed_at}
                  </p>
                </div>
                <select
                  value={reviewProducts[event.id] ?? ""}
                  onChange={(eventValue) =>
                    setReviewProducts((previous) => ({
                      ...previous,
                      [event.id]: eventValue.target.value,
                    }))
                  }
                  className="h-9 rounded-md border bg-background px-3 text-sm"
                  aria-label={t("selectProduct")}
                >
                  <option value="" disabled>
                    {t("selectProduct")}
                  </option>
                  {catalog.map((product) => (
                    <option key={product.product_id} value={product.product_id}>
                      {product.name}
                    </option>
                  ))}
                </select>
                <Input
                  type="number"
                  min="1"
                  step="1"
                  value={reviewQuantities[event.id] ?? String(event.quantity)}
                  onChange={(eventValue) =>
                    setReviewQuantities((previous) => ({
                      ...previous,
                      [event.id]: eventValue.target.value,
                    }))
                  }
                  aria-label={t("quantity")}
                />
                <div className="flex gap-2">
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => void reviewEvent(event.id, "confirmed")}
                    disabled={
                      busy || !reviewProducts[event.id]
                    }
                  >
                    {t("confirmEvent")}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void reviewEvent(event.id, "rejected")}
                    disabled={busy}
                  >
                    {t("rejectEvent")}
                  </Button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-4 text-sm text-muted-foreground">
            {t("noReviewItems")}
          </p>
        )}
      </div>
    </section>
  );
}
