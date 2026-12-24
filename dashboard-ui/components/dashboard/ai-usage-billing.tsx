"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useDashboardData } from "@/components/dashboard/data-context";
import { useAdminSession } from "@/components/dashboard/admin-session-context";
import { formatNumber } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

interface UsageGroup {
  feature?: string;
  location_id?: string;
  location_name?: string;
  spent_micros: number;
  reserved_micros: number;
}

interface UsageSummary {
  configured: boolean;
  cafe_id?: string;
  plan_name?: string;
  allowance_micros?: number;
  spent_micros?: number;
  estimated_spend_micros?: number;
  usage_cost_micros?: number;
  provider_billed_cost_micros?: number;
  reserved_micros?: number;
  usable_limit_micros?: number;
  remaining_usable_micros?: number;
  currency?: string;
  usage_bps?: number;
  status?: "normal" | "warning" | "critical" | "paused";
  platform_status?: "normal" | "warning" | "critical" | "paused" | null;
  period_start?: string;
  period_end?: string;
  projected_end_spend_micros?: number;
  by_feature?: UsageGroup[];
  by_location?: UsageGroup[];
  daily_spend?: Array<{
    date: string;
    spent_micros: number;
    reserved_micros: number;
  }>;
  requests?: Array<{
    request_id: string;
    location_id: string;
    feature: string;
    provider: string;
    model_id: string;
    status: string;
    input_tokens: number | null;
    output_tokens: number | null;
    estimated_cost_micros: number;
    provider_billed_cost_micros: number | null;
    provider_billed_currency: string | null;
    billing_currency: string;
    created_at: string;
    error_code: string | null;
  }>;
}

interface CafeOption {
  cafe_id: string;
  name: string;
  configured_currency: string;
  budget: null | {
    plan_name: string;
    retainer_micros: number;
    monthly_allowance_micros: number;
    billing_currency: string;
    period_start_day: number;
    safety_reserve_bps: number;
    daily_chat_limit: number;
  };
}

interface OpenRequest {
  request_id: string;
  cafe_id: string;
  cafe_name: string;
  location_id: string;
  feature: string;
  provider: string;
  model_id: string;
  status: string;
  estimated_cost_micros: number;
  billing_currency: string;
  reserved_cafe_micros: number;
  created_at: string;
  error_code: string | null;
}

interface PlatformUsage {
  configured: boolean;
  monthly_cap_micros?: number;
  currency?: string;
  spent_micros?: number;
  reserved_micros?: number;
  usable_limit_micros?: number;
  remaining_usable_micros?: number;
  usage_bps?: number;
  status?: "normal" | "warning" | "critical" | "paused";
  period_start?: string;
  period_end?: string;
  by_cafe?: Array<{
    cafe_id: string;
    cafe_name: string;
    spent_micros: number;
    reserved_micros: number;
  }>;
}

interface AdminState {
  cafes: CafeOption[];
  platform_budget: null | {
    monthly_cap_micros: number;
    billing_currency: string;
    period_start_day: number;
    safety_reserve_bps: number;
    fx_reserve_bps: number;
  };
  platform_usage: PlatformUsage;
  open_requests: OpenRequest[];
  audit: Array<{
    actor: string;
    action: string;
    cafe_id: string | null;
    created_at: string;
  }>;
  model: ModelStatus;
}

interface ModelStatus {
  provider: string;
  configured: boolean;
  model: string | null;
  vision_model: string | null;
}

interface AdminResponse {
  admin: Omit<AdminState, "model">;
  model: ModelStatus;
}

interface ApiError {
  error?: string;
  code?: string;
}

type TranslationKey = Parameters<ReturnType<typeof useI18n>["t"]>[0];

async function requestJson<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const response = await fetch(path, {
    cache: "no-store",
    ...init,
  });
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const message =
      typeof payload === "object"
      && payload !== null
      && "error" in payload
      && typeof (payload as ApiError).error === "string"
        ? (payload as ApiError).error
        : `Request failed (${response.status})`;
    throw new Error(message);
  }
  return payload as T;
}

function toMicros(value: string): number {
  const normalized = value.trim();
  const match = /^(\d+)(?:\.(\d{1,6}))?$/.exec(normalized);
  if (!match) throw new Error("Enter a non-negative amount with up to 6 decimals.");
  const whole = Number(match[1]);
  const fraction = Number((match[2] ?? "").padEnd(6, "0"));
  if (whole > Math.floor(Number.MAX_SAFE_INTEGER / 1_000_000)) {
    throw new Error("The amount is too large.");
  }
  const total = whole * 1_000_000 + fraction;
  if (!Number.isSafeInteger(total)) throw new Error("The amount is too large.");
  return total;
}

function fromMicros(value: number | undefined): string {
  return ((value ?? 0) / 1_000_000).toFixed(2);
}

function cafeBudgetInputs(cafe: CafeOption) {
  const budget = cafe.budget;
  return {
    plan_name: budget?.plan_name ?? "starter",
    retainer: fromMicros(budget?.retainer_micros),
    allowance: fromMicros(budget?.monthly_allowance_micros),
    currency: budget?.billing_currency ?? cafe.configured_currency,
    period_start_day: String(budget?.period_start_day ?? 1),
    reserve_percent: String((budget?.safety_reserve_bps ?? 1000) / 100),
    daily_chat_limit: String(budget?.daily_chat_limit ?? 100),
  };
}

function platformBudgetInputs(budget: NonNullable<AdminState["platform_budget"]>) {
  return {
    cap: fromMicros(budget.monthly_cap_micros),
    currency: budget.billing_currency,
    period_start_day: String(budget.period_start_day),
    reserve_percent: String(budget.safety_reserve_bps / 100),
    fx_reserve_percent: String(budget.fx_reserve_bps / 100),
  };
}

function amount(value: number, currency: string | undefined, locale: string): string {
  return `${formatNumber(value / 1_000_000, locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${currency ?? ""}`.trim();
}

function statusKey(status: UsageSummary["status"]): TranslationKey {
  if (status === "paused") return "budgetStatusPaused";
  if (status === "critical") return "budgetStatusCritical";
  if (status === "warning") return "budgetStatusWarning";
  return "budgetStatusNormal";
}

function statusVariant(
  status: UsageSummary["status"],
): "default" | "secondary" | "destructive" {
  if (status === "paused" || status === "critical") return "destructive";
  if (status === "warning") return "secondary";
  return "default";
}

function usageStatusKey(status: string): TranslationKey {
  if (status === "reserved") return "usageStatusReserved";
  if (status === "completed" || status === "reconciled") return "usageStatusCompleted";
  if (status === "failed") return "usageStatusFailed";
  return "usageStatusReconciliation";
}

function usageFeatureLabel(feature: string | undefined, t: (key: TranslationKey) => string): string {
  if (feature === "chat") return t("aiAssistant");
  if (feature === "sales_filter") return t("aiSalesFilter");
  if (feature === "ai_sales") return t("aiSalesMonitor");
  return feature ?? t("unknown");
}

function ProgressBar({ value }: { value: number }) {
  const bounded = Math.max(0, Math.min(100, value));
  return (
    <div
      className="h-2.5 w-full overflow-hidden rounded-full bg-muted"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={bounded}
    >
      <div
        className={`h-full rounded-full transition-[width] ${
          bounded >= 90 ? "bg-destructive" : bounded >= 70 ? "bg-amber-500" : "bg-primary"
        }`}
        style={{ width: `${bounded}%` }}
      />
    </div>
  );
}

function AdminField({
  label,
  value,
  onChange,
  type = "text",
  step,
  required = true,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
  step?: string;
  required?: boolean;
}) {
  return (
    <label className="grid gap-1.5 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <Input
        type={type}
        step={step}
        required={required}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

export function AiUsageBilling() {
  const { locationId } = useDashboardData();
  const { locale, t } = useI18n();
  const { setAuthenticated: setGlobalAdminAuthenticated } = useAdminSession();
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [admin, setAdmin] = useState<AdminState | null>(null);
  const [adminConfigured, setAdminConfigured] = useState<boolean | null>(null);
  const [adminAuthenticated, setAdminAuthenticated] = useState(false);
  const [adminPassword, setAdminPassword] = useState("");
  const [selectedCafeId, setSelectedCafeId] = useState("");
  const selectedCafeIdRef = useRef("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reconcileId, setReconcileId] = useState("");
  const [reconcileCost, setReconcileCost] = useState("");
  const [reconcileCurrency, setReconcileCurrency] = useState("MAD");

  const [cafeForm, setCafeForm] = useState({
    plan_name: "starter",
    retainer: "0.00",
    allowance: "0.00",
    currency: "MAD",
    period_start_day: "1",
    reserve_percent: "10",
    daily_chat_limit: "100",
  });
  const [platformForm, setPlatformForm] = useState({
    cap: "0.00",
    currency: "MAD",
    period_start_day: "1",
    reserve_percent: "10",
    fx_reserve_percent: "10",
  });
  const [pricingForm, setPricingForm] = useState({
    model_id: "",
    effective_from: new Date().toISOString().slice(0, 10),
    currency: "USD",
    input_rate: "",
    output_rate: "",
    image_rate: "",
    max_image_tokens: "0",
    max_output_tokens: "256",
  });
  const [fxForm, setFxForm] = useState({
    from_currency: "USD",
    to_currency: "MAD",
    effective_from: new Date().toISOString().slice(0, 10),
    rate: "",
  });

  const loadUsage = useCallback(async () => {
    const payload = await requestJson<{ usage: UsageSummary }>(
      `/api/ai-usage?location_id=${encodeURIComponent(locationId)}`,
    );
    setUsage(payload.usage);
  }, [locationId]);

  const loadAdmin = useCallback(async () => {
    const payload = await requestJson<AdminResponse>(
      "/api/ai-usage/admin",
    );
    setAdmin({ ...payload.admin, model: payload.model });
    setAdminAuthenticated(true);
    const cafe = payload.admin.cafes.find(
      (item) => item.cafe_id === selectedCafeIdRef.current,
    ) ?? payload.admin.cafes[0];
    const cafeId = cafe?.cafe_id ?? "";
    selectedCafeIdRef.current = cafeId;
    setSelectedCafeId(cafeId);
    if (cafe) setCafeForm(cafeBudgetInputs(cafe));
    if (payload.admin.platform_budget) {
      setPlatformForm(platformBudgetInputs(payload.admin.platform_budget));
    }
    if (payload.model.model) {
      setPricingForm((current) => ({
        ...current,
        model_id: current.model_id || payload.model.model || "",
      }));
    }
    setError(null);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void requestJson<{ usage: UsageSummary }>(
      `/api/ai-usage?location_id=${encodeURIComponent(locationId)}`,
      { signal: controller.signal },
    )
      .then((payload) => {
        if (!controller.signal.aborted) setUsage(payload.usage);
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : t("unknownError"));
        }
      });
    void requestJson<{ configured: boolean; authenticated: boolean }>(
      "/api/auth/admin/session",
      { signal: controller.signal },
    )
      .then((payload) => {
        if (controller.signal.aborted) return;
        setAdminConfigured(payload.configured);
        setAdminAuthenticated(payload.authenticated);
        setGlobalAdminAuthenticated(payload.authenticated);
        if (payload.authenticated) {
          void loadAdmin().catch((caught: unknown) => {
            if (!controller.signal.aborted) {
              setError(caught instanceof Error ? caught.message : t("unknownError"));
            }
          });
        }
      })
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : t("unknownError"));
        }
      });
    return () => controller.abort();
  }, [locationId, loadAdmin, setGlobalAdminAuthenticated, t]);

  async function submitJson(path: string, value: object) {
    await requestJson(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(value),
    });
  }

  async function saveAndRefresh(path: string, value: object) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await submitJson(path, value);
      setNotice(t("configurationSaved"));
      await Promise.all([loadUsage(), ...(adminAuthenticated ? [loadAdmin()] : [])]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("adminActionError"));
    } finally {
      setBusy(false);
    }
  }

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await submitJson("/api/auth/admin/login", { password: adminPassword });
      setGlobalAdminAuthenticated(true);
      setAdminPassword("");
      await loadAdmin();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("adminActionError"));
    } finally {
      setBusy(false);
    }
  }

  async function saveCafeBudget(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedCafeId) return;
    try {
      await saveAndRefresh("/api/ai-usage/admin/cafe-budget", {
        cafe_id: selectedCafeId,
        plan_name: cafeForm.plan_name,
        retainer_micros: toMicros(cafeForm.retainer),
        monthly_allowance_micros: toMicros(cafeForm.allowance),
        billing_currency: cafeForm.currency.toUpperCase(),
        period_start_day: Number(cafeForm.period_start_day),
        safety_reserve_bps: Math.round(Number(cafeForm.reserve_percent) * 100),
        daily_chat_limit: Number(cafeForm.daily_chat_limit),
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("adminActionError"));
    }
  }

  async function savePlatformBudget(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      await saveAndRefresh("/api/ai-usage/admin/platform-budget", {
        monthly_cap_micros: toMicros(platformForm.cap),
        billing_currency: platformForm.currency.toUpperCase(),
        period_start_day: Number(platformForm.period_start_day),
        safety_reserve_bps: Math.round(Number(platformForm.reserve_percent) * 100),
        fx_reserve_bps: Math.round(Number(platformForm.fx_reserve_percent) * 100),
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("adminActionError"));
    }
  }

  async function savePricing(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await saveAndRefresh("/api/ai-usage/admin/model-pricing", {
      provider: admin?.model.provider ?? "deepseek",
      model_id: pricingForm.model_id,
      effective_from: pricingForm.effective_from,
      billing_currency: pricingForm.currency.toUpperCase(),
      input_rate: pricingForm.input_rate,
      output_rate: pricingForm.output_rate,
      image_rate: pricingForm.image_rate || null,
      max_image_tokens: Number(pricingForm.max_image_tokens),
      max_output_tokens: Number(pricingForm.max_output_tokens),
    });
  }

  async function saveFxRate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await saveAndRefresh("/api/ai-usage/admin/fx-rate", {
      ...fxForm,
      from_currency: fxForm.from_currency.toUpperCase(),
      to_currency: fxForm.to_currency.toUpperCase(),
    });
  }

  async function reconcile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await saveAndRefresh("/api/ai-usage/admin/reconcile", {
      request_id: reconcileId,
      actual_cost: reconcileCost,
      currency: reconcileCurrency.toUpperCase(),
    });
    setReconcileCost("");
  }

  async function importCsv(event: FormEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    if (!file) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const response = await fetch("/api/ai-usage/admin/reconcile/import", {
        method: "POST",
        headers: { "Content-Type": "text/csv" },
        body: await file.text(),
      });
      const payload = (await response.json()) as {
        reconciled?: unknown[];
        errors?: Array<{ line: number; error: string }>;
        error?: string;
      };
      if (!response.ok && response.status !== 207) {
        throw new Error(payload.error ?? `Request failed (${response.status})`);
      }
      const failedRows = payload.errors?.length ?? 0;
      setNotice(
        failedRows
          ? `${payload.reconciled?.length ?? 0} · ${failedRows} ${t("reconciliationResult")}`
          : t("configurationSaved"),
      );
      if (failedRows) {
        setError(payload.errors?.map((row) => `${row.line}: ${row.error}`).join("; ") ?? null);
      }
      await Promise.all([loadUsage(), loadAdmin()]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("adminActionError"));
    } finally {
      setBusy(false);
      event.currentTarget.value = "";
    }
  }

  async function logoutAdmin() {
    await fetch("/api/auth/admin/logout", { method: "POST" });
    setAdmin(null);
    setAdminAuthenticated(false);
    setGlobalAdminAuthenticated(false);
  }

  const currency = usage?.currency ?? "MAD";
  const percentage = (usage?.usage_bps ?? 0) / 100;
  const dailyMax = Math.max(
    1,
    ...(usage?.daily_spend ?? []).map((day) => day.spent_micros),
  );
  return (
    <div className="space-y-6">
      <p className="max-w-3xl text-sm leading-6 text-muted-foreground">
        {t("aiUsageDescription")}
      </p>
      {error && (
        <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="rounded-lg border border-success/40 bg-success/5 p-3 text-sm text-success" role="status">
          {notice}
        </p>
      )}

      {usage?.configured ? (
        <>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <CardTitle>{usage.plan_name}</CardTitle>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {t("billingPeriod")}: {usage.period_start} – {usage.period_end}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Badge variant={statusVariant(usage.status)}>
                    {t(statusKey(usage.status))}
                  </Badge>
                  {usage.platform_status && usage.platform_status !== "normal" && (
                    <Badge variant={statusVariant(usage.platform_status)}>
                      {t("platformBudget")}: {t(statusKey(usage.platform_status))}
                    </Badge>
                  )}
                </div>
              </div>
            </CardHeader>
            <CardContent className="space-y-5">
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <Metric label={t("monthlyAllowance")} value={amount(usage.allowance_micros ?? 0, currency, locale)} />
                <Metric label={t("spent")} value={amount(usage.spent_micros ?? 0, currency, locale)} />
                <Metric label={t("reserved")} value={amount(usage.reserved_micros ?? 0, currency, locale)} />
                <Metric label={t("remainingUsableBudget")} value={amount(usage.remaining_usable_micros ?? 0, currency, locale)} />
              </div>
              <div className="space-y-2">
                <div className="flex justify-between gap-3 text-sm">
                  <span>{t("usageProgress")}</span>
                  <span className="tabular-nums">{formatNumber(percentage, locale, { maximumFractionDigits: 1 })}%</span>
                </div>
                <ProgressBar value={percentage} />
              </div>
              <div className="grid gap-4 sm:grid-cols-3">
                <Metric label={t("projectedSpend")} value={amount(usage.projected_end_spend_micros ?? 0, currency, locale)} />
                <Metric label={t("estimatedSpend")} value={amount(usage.estimated_spend_micros ?? 0, currency, locale)} />
                <Metric label={t("providerBilledCost")} value={amount(usage.provider_billed_cost_micros ?? 0, currency, locale)} />
              </div>
            </CardContent>
          </Card>
          <div className="grid gap-5 lg:grid-cols-2">
            <Breakdown title={t("spendingByFeature")} rows={usage.by_feature ?? []} labelField="feature" currency={currency} locale={locale} />
            <Breakdown title={t("spendingByLocation")} rows={usage.by_location ?? []} labelField="location_id" currency={currency} locale={locale} />
          </div>
          <Card>
            <CardHeader><CardTitle>{t("dailySpending")}</CardTitle></CardHeader>
            <CardContent>
              {(usage.daily_spend ?? []).length === 0 ? (
                <p className="text-sm text-muted-foreground">{t("noUsageYet")}</p>
              ) : (
                <div className="space-y-3">
                  {usage.daily_spend?.map((day) => (
                    <div key={day.date} className="grid grid-cols-[5.5rem_1fr_auto] items-center gap-3 text-sm">
                      <span className="text-muted-foreground">{day.date}</span>
                      <div className="h-2 overflow-hidden rounded-full bg-muted">
                        <div
                          className="h-full rounded-full bg-primary"
                          style={{ width: `${Math.min(100, (day.spent_micros / dailyMax) * 100)}%` }}
                        />
                      </div>
                      <span className="min-w-24 text-end tabular-nums">{amount(day.spent_micros, currency, locale)}</span>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>{t("requestHistory")}</CardTitle></CardHeader>
            <CardContent>
              {(usage.requests ?? []).length === 0 ? (
                <p className="text-sm text-muted-foreground">{t("noUsageYet")}</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[760px] text-start text-sm">
                    <thead className="border-b text-xs text-muted-foreground">
                      <tr>
                        <th className="px-2 py-2 font-medium">{t("time")}</th>
                        <th className="px-2 py-2 font-medium">{t("usageFeature")}</th>
                        <th className="px-2 py-2 font-medium">{t("modelId")}</th>
                        <th className="px-2 py-2 font-medium">{t("inputTokens")}</th>
                        <th className="px-2 py-2 font-medium">{t("outputTokens")}</th>
                        <th className="px-2 py-2 font-medium">{t("estimatedSpend")}</th>
                        <th className="px-2 py-2 font-medium">{t("providerBilledCost")}</th>
                        <th className="px-2 py-2 font-medium">{t("status")}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {usage.requests?.map((request) => (
                        <tr key={request.request_id}>
                                          <td className="whitespace-nowrap px-2 py-2">
                                            {new Date(request.created_at).toLocaleString(locale)}
                                          </td>
                                          <td className="px-2 py-2">{usageFeatureLabel(request.feature, t)}</td>
                          <td className="px-2 py-2">{request.model_id}</td>
                          <td className="px-2 py-2 tabular-nums">{request.input_tokens ?? "—"}</td>
                          <td className="px-2 py-2 tabular-nums">{request.output_tokens ?? "—"}</td>
                          <td className="px-2 py-2 tabular-nums">
                            {amount(request.estimated_cost_micros, request.billing_currency, locale)}
                          </td>
                          <td className="px-2 py-2 tabular-nums">
                            {request.provider_billed_cost_micros === null
                              ? "—"
                              : amount(
                                request.provider_billed_cost_micros,
                                request.provider_billed_currency ?? request.billing_currency,
                                locale,
                              )}
                          </td>
                          <td className="px-2 py-2">{t(usageStatusKey(request.status))}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardContent>
          </Card>
        </>
      ) : (
        <Card>
          <CardContent className="space-y-2 pt-6">
            <p className="font-medium">{t("budgetNotConfigured")}</p>
            <p className="text-sm text-muted-foreground">{t("budgetAdminSetup")}</p>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <CardTitle>{t("platformAdmin")}</CardTitle>
              <p className="mt-1 text-sm text-muted-foreground">{t("adminLoginDescription")}</p>
            </div>
            {adminAuthenticated && (
              <Button variant="outline" onClick={() => void logoutAdmin()}>
                {t("signOut")}
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-5">
          {adminConfigured === false ? (
            <div className="rounded-lg border border-dashed p-4 text-sm">
              <p>{t("adminAuthNotConfigured")}</p>
              <p className="mt-1 text-muted-foreground">{t("adminAuthSetup")}</p>
            </div>
          ) : !adminAuthenticated ? (
            <form onSubmit={(event) => void login(event)} className="flex flex-col gap-3 sm:flex-row">
              <Input
                type="password"
                autoComplete="current-password"
                aria-label={t("adminPassword")}
                placeholder={t("adminPassword")}
                value={adminPassword}
                onChange={(event) => setAdminPassword(event.target.value)}
                required
              />
              <Button type="submit" disabled={busy}>{t("adminLogin")}</Button>
            </form>
          ) : admin ? (
            <div className="space-y-6">
              {admin.platform_usage.configured ? (
                <div className="rounded-lg border p-4">
                  <div className="mb-2 flex flex-wrap justify-between gap-2 text-sm">
                    <span>{t("platformMonthlyCap")}</span>
                    <div className="flex flex-wrap items-center gap-2">
                      <span>
                        {amount(admin.platform_usage.spent_micros ?? 0, admin.platform_usage.currency, locale)}
                        {" / "}
                        {amount(admin.platform_usage.usable_limit_micros ?? 0, admin.platform_usage.currency, locale)}
                      </span>
                      {admin.platform_usage.status && (
                        <Badge variant={statusVariant(admin.platform_usage.status)}>
                          {t(statusKey(admin.platform_usage.status))}
                        </Badge>
                      )}
                    </div>
                  </div>
                  <ProgressBar value={(admin.platform_usage.usage_bps ?? 0) / 100} />
                  <p className="mt-2 text-xs text-muted-foreground">
                    {admin.platform_usage.period_start} – {admin.platform_usage.period_end}
                  </p>
                  <div className="mt-4 divide-y">
                    {admin.platform_usage.by_cafe?.map((cafe) => (
                      <div key={cafe.cafe_id} className="flex justify-between gap-3 py-2 text-sm">
                        <span>{cafe.cafe_name}</span>
                        <span className="tabular-nums">
                          {amount(cafe.spent_micros, admin.platform_usage.currency, locale)}
                          {cafe.reserved_micros > 0 && ` · ${t("reserved")}: ${amount(cafe.reserved_micros, admin.platform_usage.currency, locale)}`}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              ) : (
                <p className="rounded-lg border border-dashed p-4 text-sm">{t("budgetAdminSetup")}</p>
              )}
              <form onSubmit={(event) => void savePlatformBudget(event)} className="space-y-4 rounded-lg border p-4">
                <h3 className="font-medium">{t("platformMonthlyCap")}</h3>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                  <AdminField label={t("platformMonthlyCap")} type="number" step="0.01" value={platformForm.cap} onChange={(value) => setPlatformForm((form) => ({ ...form, cap: value }))} />
                  <AdminField label={t("billingCurrency")} value={platformForm.currency} onChange={(value) => setPlatformForm((form) => ({ ...form, currency: value }))} />
                  <AdminField label={t("periodStartDay")} type="number" value={platformForm.period_start_day} onChange={(value) => setPlatformForm((form) => ({ ...form, period_start_day: value }))} />
                  <AdminField label={t("safetyReservePercent")} type="number" step="0.1" value={platformForm.reserve_percent} onChange={(value) => setPlatformForm((form) => ({ ...form, reserve_percent: value }))} />
                  <AdminField label={t("fxReservePercent")} type="number" step="0.1" value={platformForm.fx_reserve_percent} onChange={(value) => setPlatformForm((form) => ({ ...form, fx_reserve_percent: value }))} />
                </div>
                <Button type="submit" disabled={busy}>{t("saveConfiguration")}</Button>
              </form>
              <form onSubmit={(event) => void saveCafeBudget(event)} className="space-y-4 rounded-lg border p-4">
                <h3 className="font-medium">{t("cafeBudget")}</h3>
                <label className="grid gap-1.5 text-sm sm:max-w-sm">
                  <span className="text-muted-foreground">{t("selectCafe")}</span>
                  <select
                    className="h-9 rounded-md border bg-background px-2.5"
                    value={selectedCafeId}
                    onChange={(event) => {
                      const cafeId = event.target.value;
                      selectedCafeIdRef.current = cafeId;
                      setSelectedCafeId(cafeId);
                      const cafe = admin.cafes.find((item) => item.cafe_id === cafeId);
                      if (cafe) setCafeForm(cafeBudgetInputs(cafe));
                    }}
                  >
                    {admin.cafes.map((cafe) => (
                      <option key={cafe.cafe_id} value={cafe.cafe_id}>{cafe.name}</option>
                    ))}
                  </select>
                </label>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <AdminField label={t("planName")} value={cafeForm.plan_name} onChange={(value) => setCafeForm((form) => ({ ...form, plan_name: value }))} />
                  <AdminField label={t("retainer")} type="number" step="0.01" value={cafeForm.retainer} onChange={(value) => setCafeForm((form) => ({ ...form, retainer: value }))} />
                  <AdminField label={t("monthlyAiAllowance")} type="number" step="0.01" value={cafeForm.allowance} onChange={(value) => setCafeForm((form) => ({ ...form, allowance: value }))} />
                  <AdminField label={t("billingCurrency")} value={cafeForm.currency} onChange={(value) => setCafeForm((form) => ({ ...form, currency: value }))} />
                  <AdminField label={t("periodStartDay")} type="number" value={cafeForm.period_start_day} onChange={(value) => setCafeForm((form) => ({ ...form, period_start_day: value }))} />
                  <AdminField label={t("safetyReservePercent")} type="number" step="0.1" value={cafeForm.reserve_percent} onChange={(value) => setCafeForm((form) => ({ ...form, reserve_percent: value }))} />
                  <AdminField label={t("dailyChatLimit")} type="number" value={cafeForm.daily_chat_limit} onChange={(value) => setCafeForm((form) => ({ ...form, daily_chat_limit: value }))} />
                </div>
                <Button type="submit" disabled={busy || !selectedCafeId}>{t("saveConfiguration")}</Button>
              </form>
              <form onSubmit={(event) => void savePricing(event)} className="space-y-4 rounded-lg border p-4">
                <h3 className="font-medium">
                  {t("modelPricing")} · {admin.model.provider}
                </h3>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <AdminField label={t("modelId")} value={pricingForm.model_id} onChange={(value) => setPricingForm((form) => ({ ...form, model_id: value }))} />
                  <AdminField label={t("effectiveFrom")} type="date" value={pricingForm.effective_from} onChange={(value) => setPricingForm((form) => ({ ...form, effective_from: value }))} />
                  <AdminField label={t("billingCurrency")} value={pricingForm.currency} onChange={(value) => setPricingForm((form) => ({ ...form, currency: value }))} />
                  <AdminField label={t("inputRatePerMillion")} type="number" step="0.000001" value={pricingForm.input_rate} onChange={(value) => setPricingForm((form) => ({ ...form, input_rate: value }))} />
                  <AdminField label={t("outputRatePerMillion")} type="number" step="0.000001" value={pricingForm.output_rate} onChange={(value) => setPricingForm((form) => ({ ...form, output_rate: value }))} />
                  <AdminField label={t("imageRatePerRequest")} type="number" step="0.000001" value={pricingForm.image_rate} required={false} onChange={(value) => setPricingForm((form) => ({ ...form, image_rate: value }))} />
                  <AdminField label={t("maxImageTokens")} type="number" value={pricingForm.max_image_tokens} onChange={(value) => setPricingForm((form) => ({ ...form, max_image_tokens: value }))} />
                  <AdminField label={t("maxOutputTokens")} type="number" value={pricingForm.max_output_tokens} onChange={(value) => setPricingForm((form) => ({ ...form, max_output_tokens: value }))} />
                </div>
                <Button type="submit" disabled={busy}>{t("saveConfiguration")}</Button>
                <div className="text-xs text-muted-foreground">
                  {admin.model.model && <p>Chat model: {admin.model.model}</p>}
                  {admin.model.vision_model && <p>Vision model: {admin.model.vision_model}</p>}
                </div>
              </form>
              <form onSubmit={(event) => void saveFxRate(event)} className="space-y-4 rounded-lg border p-4">
                <h3 className="font-medium">{t("fxRate")}</h3>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  <AdminField label={t("fromCurrency")} value={fxForm.from_currency} onChange={(value) => setFxForm((form) => ({ ...form, from_currency: value }))} />
                  <AdminField label={t("toCurrency")} value={fxForm.to_currency} onChange={(value) => setFxForm((form) => ({ ...form, to_currency: value }))} />
                  <AdminField label={t("effectiveFrom")} type="date" value={fxForm.effective_from} onChange={(value) => setFxForm((form) => ({ ...form, effective_from: value }))} />
                  <AdminField label={t("exchangeRate")} type="number" step="0.000001" value={fxForm.rate} onChange={(value) => setFxForm((form) => ({ ...form, rate: value }))} />
                </div>
                <Button type="submit" disabled={busy}>{t("saveConfiguration")}</Button>
              </form>
              {admin.open_requests.length > 0 && (
                <Card size="sm">
                  <CardHeader><CardTitle>{t("openRequests")}</CardTitle></CardHeader>
                  <CardContent className="space-y-3">
                    {admin.open_requests.map((request) => (
                      <div key={request.request_id} className="rounded-lg border p-3">
                        <div className="flex flex-wrap justify-between gap-2 text-sm">
                          <span>{request.cafe_name} · {request.location_id} · {request.feature}</span>
                          <span>{request.status}</span>
                        </div>
                        <p className="mt-1 break-all font-mono text-xs text-muted-foreground">{request.request_id}</p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {t("reserved")}: {amount(request.reserved_cafe_micros, currency, locale)}
                          {request.error_code ? ` · ${request.error_code}` : ""}
                        </p>
                      </div>
                    ))}
                    <form onSubmit={(event) => void reconcile(event)} className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                      <AdminField label={t("requestId")} value={reconcileId} onChange={setReconcileId} />
                      <AdminField label={t("actualCost")} type="number" step="0.000001" value={reconcileCost} onChange={setReconcileCost} />
                      <AdminField label={t("billingCurrency")} value={reconcileCurrency} onChange={setReconcileCurrency} />
                      <div className="flex items-end"><Button type="submit" disabled={busy}>{t("reconcileRequest")}</Button></div>
                    </form>
                  </CardContent>
                </Card>
              )}
              {admin.open_requests.length === 0 && (
                <div className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
                  {t("noOpenRequests")}
                </div>
              )}
              <div className="flex flex-wrap items-center gap-3">
                <label className="text-sm">
                  <span className="sr-only">{t("uploadReconciliationCsv")}</span>
                  <Input
                    type="file"
                    accept=".csv,text/csv"
                    disabled={busy}
                    onChange={(event) => void importCsv(event)}
                    aria-label={t("uploadReconciliationCsv")}
                  />
                </label>
                <span className="text-sm text-muted-foreground">{t("uploadReconciliationCsv")}</span>
              </div>
              <Card size="sm">
                <CardHeader><CardTitle>{t("auditHistory")}</CardTitle></CardHeader>
                <CardContent className="divide-y">
                  {admin.audit.length === 0 ? (
                    <p className="text-sm text-muted-foreground">{t("noUsageYet")}</p>
                  ) : admin.audit.slice(0, 10).map((entry, index) => (
                    <div key={`${entry.created_at}-${index}`} className="flex flex-wrap justify-between gap-2 py-2 text-sm">
                      <span>{entry.action}{entry.cafe_id ? ` · ${entry.cafe_id}` : ""}</span>
                      <span className="text-muted-foreground">{entry.created_at}</span>
                    </div>
                  ))}
                </CardContent>
              </Card>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">{t("loading")}</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-muted/50 p-4">
      <p className="text-sm text-muted-foreground">{label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums">{value}</p>
    </div>
  );
}

function Breakdown({
  title,
  rows,
  labelField,
  currency,
  locale,
}: {
  title: string;
  rows: UsageGroup[];
  labelField: "feature" | "location_id";
  currency: string;
  locale: string;
}) {
  const { t } = useI18n();
  return (
    <Card>
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent className="divide-y">
        {rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("noUsageYet")}</p>
        ) : rows.map((row) => (
          <div key={row[labelField]} className="flex flex-wrap justify-between gap-2 py-2 text-sm">
            <span>
              {labelField === "feature"
                ? usageFeatureLabel(row.feature, t)
                : row.location_name ?? row.location_id ?? t("unknown")}
            </span>
            <span className="tabular-nums">{amount(row.spent_micros, currency, locale)}</span>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
