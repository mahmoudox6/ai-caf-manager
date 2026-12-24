"use client";

import { FormEvent, useMemo, useState } from "react";
import { HugeiconsIcon } from "@hugeicons/react";
import { ArrowRight01Icon, CheckmarkCircle01Icon } from "@hugeicons/core-free-icons";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useDashboardData } from "@/components/dashboard/data-context";
import { useDashboardNavigation } from "@/components/dashboard/navigation-context";
import { formatDateTime, formatNumber } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import type { CafeAlert, CafeAlertSettings } from "@/hooks/use-cafe-dashboard";

type TranslationKey = Parameters<ReturnType<typeof useI18n>["t"]>[0];

const alertCopy: Record<
  CafeAlert["type"],
  { title: TranslationKey; explanation: TranslationKey; action: TranslationKey }
> = {
  sales_mismatch: {
    title: "alertSalesMismatchTitle",
    explanation: "alertSalesMismatchExplanation",
    action: "alertSalesMismatchAction",
  },
  cash_discrepancy: {
    title: "alertCashDiscrepancyTitle",
    explanation: "alertCashDiscrepancyExplanation",
    action: "alertCashDiscrepancyAction",
  },
  camera_offline: {
    title: "alertCameraOfflineTitle",
    explanation: "alertCameraOfflineExplanation",
    action: "alertCameraOfflineAction",
  },
  over_capacity: {
    title: "alertOverCapacityTitle",
    explanation: "alertOverCapacityExplanation",
    action: "alertOverCapacityAction",
  },
  unknown_product: {
    title: "alertUnknownProductTitle",
    explanation: "alertUnknownProductExplanation",
    action: "alertUnknownProductAction",
  },
};

const severityStyles: Record<CafeAlert["severity"], string> = {
  info: "border-s-sky-500",
  warning: "border-s-amber-500",
  critical: "border-s-destructive",
};

const severityKeys: Record<CafeAlert["severity"], TranslationKey> = {
  info: "alertSeverityInfo",
  warning: "alertSeverityWarning",
  critical: "alertSeverityCritical",
};

const statusKeys: Record<CafeAlert["status"], TranslationKey> = {
  active: "alertStatusActive",
  acknowledged: "alertStatusAcknowledged",
  resolved: "alertStatusResolved",
};

function replaceValues(
  template: string,
  values: Record<string, string>,
): string {
  return template.replace(/\{([^}]+)\}/g, (match, key: string) => values[key] ?? match);
}

function amount(cents: number, locale: string, currency: string): string {
  return `${formatNumber(cents / 100, locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${currency}`;
}

function AlertSettingsForm({
  settings,
  onSave,
}: {
  settings: CafeAlertSettings;
  onSave: (
    values: Omit<CafeAlertSettings, "location_id" | "updated_at">,
  ) => Promise<void>;
}) {
  const { t } = useI18n();
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({
    salesDifferencePercent: String(settings.sales_difference_percent),
    salesDifferenceCents: String(settings.sales_difference_cents),
    cashDiscrepancyCents: String(settings.cash_discrepancy_cents),
    heartbeatTimeoutSeconds: String(settings.camera_heartbeat_timeout_seconds),
    occupancyCapacity:
      settings.occupancy_capacity === null
        ? ""
        : String(settings.occupancy_capacity),
  });

  async function submitSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      await onSave({
        sales_difference_percent: Number(form.salesDifferencePercent),
        sales_difference_cents: Number(form.salesDifferenceCents),
        cash_discrepancy_cents: Number(form.cashDiscrepancyCents),
        camera_heartbeat_timeout_seconds: Number(form.heartbeatTimeoutSeconds),
        occupancy_capacity:
          form.occupancyCapacity.trim() === ""
            ? null
            : Number(form.occupancyCapacity),
      });
      setSaved(true);
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : t("alertSettingsError"),
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("alertSettings")}</CardTitle>
        <p className="text-sm text-muted-foreground">
          {t("alertSettingsDescription")}
        </p>
      </CardHeader>
      <CardContent>
        <form onSubmit={submitSettings} className="space-y-4">
          <p className="text-xs text-muted-foreground">
            {t("alertsThresholdHelp")}
          </p>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
            <label className="grid gap-1.5 text-sm">
              {t("salesDifferencePercent")}
              <Input
                type="number"
                min="0.1"
                max="1000"
                step="0.1"
                required
                value={form.salesDifferencePercent}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    salesDifferencePercent: event.target.value,
                  }))
                }
              />
            </label>
            <label className="grid gap-1.5 text-sm">
              {t("salesDifferenceCents")}
              <Input
                type="number"
                min="0"
                step="1"
                required
                value={form.salesDifferenceCents}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    salesDifferenceCents: event.target.value,
                  }))
                }
              />
            </label>
            <label className="grid gap-1.5 text-sm">
              {t("cashDiscrepancyThreshold")}
              <Input
                type="number"
                min="0"
                step="1"
                required
                value={form.cashDiscrepancyCents}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    cashDiscrepancyCents: event.target.value,
                  }))
                }
              />
            </label>
            <label className="grid gap-1.5 text-sm">
              {t("cameraHeartbeatTimeout")}
              <Input
                type="number"
                min="10"
                max="86400"
                step="1"
                required
                value={form.heartbeatTimeoutSeconds}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    heartbeatTimeoutSeconds: event.target.value,
                  }))
                }
              />
            </label>
            <label className="grid gap-1.5 text-sm">
              {t("occupancyCapacity")}
              <Input
                type="number"
                min="1"
                step="1"
                value={form.occupancyCapacity}
                placeholder={t("capacityUnset")}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    occupancyCapacity: event.target.value,
                  }))
                }
              />
            </label>
          </div>
          {error && (
            <p className="text-sm text-destructive" role="alert">
              {error}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={saving}>
              {saving ? t("savingAlertSettings") : t("saveAlertSettings")}
            </Button>
            {saved && (
              <span className="text-sm text-success" role="status">
                {t("alertSettingsSaved")}
              </span>
            )}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function AlertsPage() {
  const { t, locale } = useI18n();
  const { setActivePage } = useDashboardNavigation();
  const {
    locationId,
    locations,
    alerts,
    alertSettings,
    alertsLoading,
    alertsError,
    acknowledgeAlert,
    saveAlertSettings,
  } = useDashboardData();
  const [statusFilter, setStatusFilter] = useState("all");
  const [severityFilter, setSeverityFilter] = useState("all");
  const [acknowledgingId, setAcknowledgingId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const filteredAlerts = useMemo(
    () =>
      alerts.filter(
        (alert) =>
          (statusFilter === "all" || alert.status === statusFilter) &&
          (severityFilter === "all" || alert.severity === severityFilter),
      ),
    [alerts, severityFilter, statusFilter],
  );
  const locationName =
    locations.find((location) => location.location_id === locationId)?.name ??
    locationId;

  function explanation(alert: CafeAlert): string {
    const details = alert.details;
    const date = String(details.business_date ?? "");
    const values: Record<string, string> = {
      pos: amount(Number(details.pos_net_sales_cents ?? 0), locale, t("madCurrency")),
      ai: amount(Number(details.ai_estimated_sales_cents ?? 0), locale, t("madCurrency")),
      difference: amount(
        Number(
          details.discrepancy_cents ??
            details.difference_cents ??
            0,
        ),
        locale,
        t("madCurrency"),
      ),
      percent: formatNumber(Number(details.difference_percent ?? 0), locale, {
        maximumFractionDigits: 2,
      }),
      date,
      camera: String(details.camera_id ?? ""),
      timeout: formatNumber(Number(details.timeout_seconds ?? 0), locale),
      occupancy: formatNumber(Number(details.occupancy ?? 0), locale),
      capacity: formatNumber(Number(details.capacity ?? 0), locale),
      quantity: formatNumber(Number(details.quantity ?? 0), locale),
      time: details.observed_at
        ? formatDateTime(String(details.observed_at), locale)
        : "",
    };
    const rendered = replaceValues(
      t(alertCopy[alert.type].explanation),
      values,
    );
    const productLabel = details.product_label;
    return typeof productLabel === "string" && productLabel
      ? `${rendered} (${productLabel})`
      : rendered;
  }

  async function onAcknowledge(alertId: number) {
    setAcknowledgingId(alertId);
    setActionError(null);
    try {
      await acknowledgeAlert(alertId);
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : t("alertsLoadError"),
      );
    } finally {
      setAcknowledgingId(null);
    }
  }

  return (
    <div className="space-y-6">
      <p className="max-w-3xl text-sm text-muted-foreground">
        {t("alertsDescription")}
      </p>

      {alertSettings && (
        <AlertSettingsForm
          key={`${alertSettings.location_id}:${alertSettings.updated_at ?? "default"}`}
          settings={alertSettings}
          onSave={saveAlertSettings}
        />
      )}

      <div className="flex flex-wrap items-center gap-3">
        <label className="grid gap-1 text-xs font-medium text-muted-foreground">
          {t("alertFilterStatus")}
          <select
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
            className="h-9 min-w-40 rounded-md border bg-background px-3 text-sm text-foreground"
          >
            <option value="all">{t("allStatuses")}</option>
            <option value="active">{t("alertStatusActive")}</option>
            <option value="acknowledged">{t("alertStatusAcknowledged")}</option>
            <option value="resolved">{t("alertStatusResolved")}</option>
          </select>
        </label>
        <label className="grid gap-1 text-xs font-medium text-muted-foreground">
          {t("alertFilterSeverity")}
          <select
            value={severityFilter}
            onChange={(event) => setSeverityFilter(event.target.value)}
            className="h-9 min-w-40 rounded-md border bg-background px-3 text-sm text-foreground"
          >
            <option value="all">{t("allSeverities")}</option>
            <option value="info">{t("alertSeverityInfo")}</option>
            <option value="warning">{t("alertSeverityWarning")}</option>
            <option value="critical">{t("alertSeverityCritical")}</option>
          </select>
        </label>
      </div>

      {(alertsError || actionError) && (
        <p className="text-sm text-destructive" role="alert">
          {actionError ?? alertsError ?? t("alertsLoadError")}
        </p>
      )}

      {alertsLoading ? (
        <p className="text-sm text-muted-foreground">{t("loadingAlerts")}</p>
      ) : filteredAlerts.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            {t("noAlerts")}
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-3">
          {filteredAlerts.map((alert) => (
            <Card
              key={alert.id}
              className={`border-s-4 ${severityStyles[alert.severity]}`}
            >
              <CardContent className="space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 space-y-1">
                    <h2 className="font-semibold">
                      {t(alertCopy[alert.type].title)}
                    </h2>
                    <p className="text-sm text-muted-foreground">
                      {explanation(alert)}
                    </p>
                  </div>
                  <div className="flex shrink-0 flex-wrap gap-2">
                    <Badge
                      variant={
                        alert.severity === "critical"
                          ? "destructive"
                          : alert.severity === "warning"
                            ? "outline"
                            : "secondary"
                      }
                    >
                      {t(severityKeys[alert.severity])}
                    </Badge>
                    <Badge variant="outline">{t(statusKeys[alert.status])}</Badge>
                  </div>
                </div>
                <p className="text-sm">
                  <span className="font-medium">{t("suggestedAction")}: </span>
                  {t(alertCopy[alert.type].action)}
                </p>
                <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-3 text-xs text-muted-foreground">
                  <span>
                    {formatDateTime(alert.created_at, locale)} · {locationName}
                  </span>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setActivePage(alert.source_page)}
                    >
                      <HugeiconsIcon icon={ArrowRight01Icon} />
                      {t("openSourcePage")}
                    </Button>
                    {alert.status === "active" && (
                      <Button
                        type="button"
                        size="sm"
                        onClick={() => void onAcknowledge(alert.id)}
                        disabled={acknowledgingId === alert.id}
                      >
                        <HugeiconsIcon icon={CheckmarkCircle01Icon} />
                        {t("acknowledgeAlert")}
                      </Button>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
