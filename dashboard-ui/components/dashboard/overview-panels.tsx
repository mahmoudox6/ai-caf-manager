"use client";

import Link from "next/link";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useCameras } from "@/hooks/use-cameras";
import type { CafeAlert, SalesReport } from "@/hooks/use-cafe-dashboard";
import { formatCurrency, formatDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

const alertTone: Record<CafeAlert["severity"], string> = {
  info: "bg-muted-foreground",
  warning: "bg-warning",
  critical: "bg-destructive",
};

const cameraTone: Record<string, string> = {
  healthy: "text-success",
  reconnecting: "text-warning",
  offline: "text-destructive",
  disabled: "text-muted-foreground",
  restart_required: "text-warning",
};

interface OverviewPanelsProps {
  locationId: string;
  alerts: CafeAlert[];
  alertsLoading: boolean;
  alertsError: string | null;
  sales: SalesReport | null;
  salesLoading: boolean;
  aiSalesAvailable: boolean;
  currency: string;
}

export function OverviewPanels({
  locationId,
  alerts,
  alertsLoading,
  alertsError,
  sales,
  salesLoading,
  aiSalesAvailable,
  currency,
}: OverviewPanelsProps) {
  const { locale, t } = useI18n();
  const { cameras, loading: camerasLoading, error: camerasError } =
    useCameras(locationId, 15000, t("cameraLoadError"));
  const activeAlerts = alerts
    .filter((alert) => alert.status === "active")
    .slice(0, 4);
  const products = sales?.products.slice(0, 3) ?? [];

  const severityLabel = (severity: CafeAlert["severity"]) => ({
    info: t("alertSeverityInfo"),
    warning: t("alertSeverityWarning"),
    critical: t("alertSeverityCritical"),
  })[severity];

  const cameraStatusLabel = (status: string) => ({
    healthy: t("connected"),
    reconnecting: t("cameraReconnecting"),
    offline: t("offline"),
    disabled: t("cameraDisabled"),
    restart_required: t("cameraRestartRequired"),
  })[status] ?? status;

  return (
    <div className="space-y-4">
      <Card className="shadow-none">
        <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
          <CardTitle className="text-base">{t("dashboardAlerts")}</CardTitle>
          <Link
            href="/dashboard/alerts"
            className="text-sm font-medium text-primary hover:underline"
          >
            {t("viewAll")}
          </Link>
        </CardHeader>
        <CardContent>
          {alertsLoading ? (
            <p className="text-sm text-muted-foreground">{t("loadingAlerts")}</p>
          ) : alertsError ? (
            <p className="text-sm text-destructive" role="alert">{alertsError}</p>
          ) : activeAlerts.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("noActiveAlerts")}</p>
          ) : (
            <ul className="divide-y">
              {activeAlerts.map((alert) => (
                <li key={alert.id} className="py-3 first:pt-0 last:pb-0">
                  <Link
                    href={`/dashboard/${alert.source_page}`}
                    className="block rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <span className="flex items-center gap-2 text-xs text-muted-foreground">
                      <span className={`size-2 shrink-0 rounded-full ${alertTone[alert.severity]}`} />
                      {severityLabel(alert.severity)}
                      <span aria-hidden="true">·</span>
                      {formatDateTime(alert.created_at, locale)}
                    </span>
                    <span className="mt-1 block text-sm font-medium">{alert.title}</span>
                    <span className="mt-1 block line-clamp-2 text-xs leading-5 text-muted-foreground">
                      {alert.explanation}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card className="shadow-none">
        <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
          <CardTitle className="text-base">{t("cameraManagement")}</CardTitle>
          <Link
            href="/dashboard/cameras"
            className="text-sm font-medium text-primary hover:underline"
          >
            {t("viewAll")}
          </Link>
        </CardHeader>
        <CardContent>
          {camerasLoading ? (
            <p className="text-sm text-muted-foreground">{t("loading")}</p>
          ) : camerasError ? (
            <p className="text-sm text-destructive" role="alert">{camerasError}</p>
          ) : cameras.length === 0 ? (
            <div className="space-y-2">
              <p className="text-sm text-muted-foreground">{t("noCamerasConfigured")}</p>
              <Link
                href="/dashboard/cameras"
                className="inline-block text-sm font-medium text-primary hover:underline"
              >
                {t("addCamera")}
              </Link>
            </div>
          ) : (
            <ul className="space-y-3">
              {cameras.slice(0, 4).map((camera) => (
                <li key={camera.camera_id} className="flex items-start justify-between gap-3">
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium">{camera.camera_name}</span>
                    <span className="mt-1 block text-xs text-muted-foreground">
                      {camera.last_frame_at
                        ? `${t("lastFrame")}: ${formatDateTime(camera.last_frame_at, locale)}`
                        : t("noPreview")}
                    </span>
                  </span>
                  <span className={`shrink-0 text-xs ${cameraTone[camera.connection_status] ?? "text-muted-foreground"}`}>
                    {cameraStatusLabel(camera.connection_status)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card className="shadow-none">
        <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
          <CardTitle className="text-base">{t("topProduct")}</CardTitle>
          <Link
            href="/dashboard/ai-sales"
            className="text-sm font-medium text-primary hover:underline"
          >
            {t("viewAll")}
          </Link>
        </CardHeader>
        <CardContent>
          {salesLoading ? (
            <p className="text-sm text-muted-foreground">{t("loading")}</p>
          ) : !aiSalesAvailable ? (
            <p className="text-sm text-muted-foreground">{t("noSales")}</p>
          ) : products.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("noSales")}</p>
          ) : (
            <ol className="space-y-3">
              {products.map((product, index) => (
                <li key={product.product_id} className="flex items-center justify-between gap-3">
                  <span className="flex min-w-0 items-center gap-3">
                    <span className="text-xs tabular-nums text-muted-foreground">{index + 1}</span>
                    <span className="truncate text-sm">{product.name}</span>
                  </span>
                  <span className="shrink-0 text-sm tabular-nums">
                    {formatCurrency(product.revenue_cents / 100, currency, locale)}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
