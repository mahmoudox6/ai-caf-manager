"use client";

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useAdminSession } from "@/components/dashboard/admin-session-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { formatNumber } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

interface AdminCafe {
  cafe_id: string;
  name: string;
  configured_currency: string;
  budget: null | {
    plan_name: string;
    monthly_allowance_micros: number;
    billing_currency: string;
  };
}

interface CafeSpending {
  cafe_id: string;
  cafe_name: string;
  spent_micros: number;
  reserved_micros: number;
}

interface AdminSnapshot {
  cafes: AdminCafe[];
  platform_usage: {
    configured: boolean;
    currency?: string;
    monthly_cap_micros?: number;
    spent_micros?: number;
    reserved_micros?: number;
    usable_limit_micros?: number;
    remaining_usable_micros?: number;
    usage_bps?: number;
    status?: "normal" | "warning" | "critical" | "paused";
    period_start?: string;
    period_end?: string;
    by_cafe?: CafeSpending[];
  };
}

interface ChartPoint {
  label: string;
  value: number;
}

type TranslationKey = Parameters<ReturnType<typeof useI18n>["t"]>[0];

function money(value: number, currency: string, locale: string) {
  return `${formatNumber(value / 1_000_000, locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${currency}`;
}

function statusKey(
  status: AdminSnapshot["platform_usage"]["status"],
): TranslationKey {
  if (status === "paused") return "budgetStatusPaused";
  if (status === "critical") return "budgetStatusCritical";
  if (status === "warning") return "budgetStatusWarning";
  return "budgetStatusNormal";
}

function statusVariant(
  status: AdminSnapshot["platform_usage"]["status"],
): "default" | "secondary" | "destructive" {
  if (status === "paused" || status === "critical") return "destructive";
  if (status === "warning") return "secondary";
  return "default";
}

function errorMessage(payload: unknown, fallback: string) {
  if (
    typeof payload === "object"
    && payload !== null
    && "error" in payload
    && typeof payload.error === "string"
  ) {
    return payload.error;
  }
  return fallback;
}

async function fetchAdminSnapshot(
  signal: AbortSignal | undefined,
  fallback: string,
): Promise<AdminSnapshot> {
  const response = await fetch("/api/ai-usage/admin", {
    cache: "no-store",
    signal,
  });
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    throw new Error(errorMessage(payload, `Request failed (${response.status})`));
  }
  if (
    typeof payload !== "object"
    || payload === null
    || !("admin" in payload)
    || typeof payload.admin !== "object"
    || payload.admin === null
  ) {
    throw new Error(fallback);
  }
  return payload.admin as AdminSnapshot;
}

function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail?: string;
}) {
  return (
    <Card>
      <CardContent className="space-y-1 p-4 sm:p-5">
        <p className="text-sm text-muted-foreground">{label}</p>
        <p className="break-words text-xl font-semibold tabular-nums">{value}</p>
        {detail && <p className="text-xs text-muted-foreground">{detail}</p>}
      </CardContent>
    </Card>
  );
}

function AdminChart({
  title,
  data,
  currency,
  locale,
}: {
  title: string;
  data: ChartPoint[];
  currency: string;
  locale: string;
}) {
  const { t } = useI18n();
  const chartDescription = data
    .map((point) => `${point.label}: ${money(point.value, currency, locale)}`)
    .join("; ");

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-3">
        <CardTitle>{title}</CardTitle>
        <Badge variant="outline">{t("liveData")}</Badge>
      </CardHeader>
      <CardContent>
        {data.length === 0 ? (
          <p className="grid h-56 place-items-center text-center text-sm text-muted-foreground">
            {t("noUsageYet")}
          </p>
        ) : (
          <div
            className="h-56 w-full"
            role="img"
            aria-label={`${title}. ${chartDescription}`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="label"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                  tickFormatter={(value: number) => formatNumber(value, locale, { maximumFractionDigits: 0 })}
                  width={48}
                />
                <Tooltip
                  formatter={(value) => money(Number(value ?? 0), currency, locale)}
                  contentStyle={{
                    background: "var(--card)",
                    borderColor: "var(--border)",
                    borderRadius: "0.75rem",
                    color: "var(--foreground)",
                  }}
                />
                <Bar dataKey="value" fill="var(--chart-1)" radius={[4, 4, 0, 0]} maxBarSize={40} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function AdminDashboard() {
  const { locale, t } = useI18n();
  const {
    configured,
    authenticated,
    loading: sessionLoading,
    error: sessionError,
    setAuthenticated,
    refresh: refreshSession,
  } = useAdminSession();
  const [snapshot, setSnapshot] = useState<AdminSnapshot | null>(null);
  const [loadingData, setLoadingData] = useState(false);
  const [dataError, setDataError] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);

  const loadSnapshot = useCallback(async (signal?: AbortSignal) => {
    setLoadingData(true);
    setDataError(null);
    try {
      setSnapshot(await fetchAdminSnapshot(signal, t("adminLoadError")));
    } catch (caught) {
      if (caught instanceof DOMException && caught.name === "AbortError") return;
      setDataError(caught instanceof Error ? caught.message : t("adminLoadError"));
    } finally {
      setLoadingData(false);
    }
  }, [t]);

  useEffect(() => {
    if (!authenticated) return;
    const controller = new AbortController();
    void fetchAdminSnapshot(controller.signal, t("adminLoadError"))
      .then((payload) => {
        setSnapshot(payload);
        setDataError(null);
      })
      .catch((caught: unknown) => {
        if (!(caught instanceof DOMException && caught.name === "AbortError")) {
          setDataError(caught instanceof Error ? caught.message : t("adminLoadError"));
        }
      });
    return () => controller.abort();
  }, [authenticated, t]);

  const allowanceByCurrency = useMemo(() => {
    const totals = new Map<string, number>();
    for (const cafe of snapshot?.cafes ?? []) {
      if (!cafe.budget) continue;
      totals.set(
        cafe.budget.billing_currency,
        (totals.get(cafe.budget.billing_currency) ?? 0)
          + cafe.budget.monthly_allowance_micros,
      );
    }
    return [...totals.entries()];
  }, [snapshot]);

  const filteredCafes = useMemo(() => {
    const query = search.trim().toLocaleLowerCase(locale);
    return (snapshot?.cafes ?? []).filter((cafe) => {
      return !query || [cafe.name, cafe.cafe_id, cafe.budget?.plan_name ?? ""]
        .some((value) => value.toLocaleLowerCase(locale).includes(query));
    });
  }, [locale, search, snapshot]);

  const pageSize = 10;
  const pageCount = Math.max(1, Math.ceil(filteredCafes.length / pageSize));
  const currentPage = Math.min(page, pageCount - 1);
  const visibleCafes = filteredCafes.slice(
    currentPage * pageSize,
    (currentPage + 1) * pageSize,
  );
  const platform = snapshot?.platform_usage;
  const platformCurrency = platform?.currency ?? "MAD";
  const missingBudgetCount = snapshot?.cafes.filter((cafe) => !cafe.budget).length ?? 0;

  const cafeUsage = (platform?.by_cafe ?? []).map((cafe) => ({
    label: cafe.cafe_name,
    value: cafe.spent_micros,
  }));
  const cafeUsageById = new Map(
    (platform?.by_cafe ?? []).map((cafe) => [cafe.cafe_id, cafe]),
  );

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setDataError(null);
    try {
      const response = await fetch("/api/auth/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      let payload: unknown;
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }
      if (!response.ok) {
        throw new Error(errorMessage(payload, `Request failed (${response.status})`));
      }
      setPassword("");
      setAuthenticated(true);
      setSnapshot(null);
      await refreshSession();
    } catch (caught) {
      setDataError(caught instanceof Error ? caught.message : t("adminLoginError"));
    } finally {
      setBusy(false);
    }
  }

  async function logout() {
    setBusy(true);
    try {
      const response = await fetch("/api/auth/admin/logout", { method: "POST" });
      if (!response.ok) throw new Error(`Request failed (${response.status})`);
      setSnapshot(null);
      setAuthenticated(false);
    } catch (caught) {
      setDataError(caught instanceof Error ? caught.message : t("adminLogoutError"));
    } finally {
      setBusy(false);
    }
  }

  const statusText = (status: NonNullable<typeof platform>["status"]) =>
    t(statusKey(status));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">{t("adminDashboard")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{t("adminDashboardSubtitle")}</p>
        </div>
        {authenticated && (
          <Button variant="outline" onClick={() => void logout()} disabled={busy}>
            {t("adminSignOut")}
          </Button>
        )}
      </div>

      {sessionLoading ? (
        <Card>
          <CardContent className="p-6 text-sm text-muted-foreground" role="status">
            {t("loading")}
          </CardContent>
        </Card>
      ) : configured === false ? (
        <Card>
          <CardHeader><CardTitle>{t("adminAuthNotConfigured")}</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <p className="text-sm text-muted-foreground">{t("adminAuthSetup")}</p>
            <p className="text-sm text-muted-foreground">{t("adminDataDependency")}</p>
          </CardContent>
        </Card>
      ) : !authenticated ? (
        <Card className="max-w-xl">
          <CardHeader>
            <CardTitle>{t("platformAdmin")}</CardTitle>
            <p className="text-sm text-muted-foreground">{t("adminLoginDescription")}</p>
          </CardHeader>
          <CardContent className="space-y-4">
            <form onSubmit={(event) => void login(event)} className="flex flex-col gap-3 sm:flex-row">
              <Input
                type="password"
                autoComplete="current-password"
                aria-label={t("adminPassword")}
                placeholder={t("adminPassword")}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
              <Button type="submit" disabled={busy}>{t("adminLogin")}</Button>
            </form>
            {(dataError || sessionError) && (
              <p role="alert" className="text-sm text-destructive">
                {dataError ?? sessionError}
              </p>
            )}
            <p className="text-sm text-muted-foreground">{t("adminDataDependency")}</p>
          </CardContent>
        </Card>
      ) : (loadingData || (authenticated && !snapshot && !dataError)) ? (
        <Card>
          <CardContent className="p-6 text-sm text-muted-foreground" role="status">
            {t("loading")}
          </CardContent>
        </Card>
      ) : dataError && !snapshot ? (
        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-3 p-6">
            <p role="alert" className="text-sm text-destructive">{dataError}</p>
            <Button variant="outline" onClick={() => void loadSnapshot()}>{t("retry")}</Button>
          </CardContent>
        </Card>
      ) : snapshot ? (
        <>
          {dataError && (
            <p className="rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive" role="alert">
              {dataError}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Metric
              label={t("totalCafes")}
              value={formatNumber(snapshot.cafes.length, locale)}
              detail={t("liveData")}
            />
            <Metric
              label={t("missingCafeBudgets")}
              value={formatNumber(missingBudgetCount, locale)}
              detail={t("liveData")}
            />
            <Metric
              label={t("monthlyLlmSpending")}
              value={platform?.configured
                ? money(platform.spent_micros ?? 0, platformCurrency, locale)
                : "—"}
              detail={platform?.period_start && platform.period_end
                ? `${platform.period_start} – ${platform.period_end}`
                : t("budgetAdminSetup")}
            />
            <Metric
              label={t("platformRemaining")}
              value={platform?.configured
                ? money(platform.remaining_usable_micros ?? 0, platformCurrency, locale)
                : "—"}
              detail={platform?.configured ? statusText(platform.status) : t("budgetAdminSetup")}
            />
          </div>

          <div className="grid gap-3 lg:grid-cols-[1.4fr_1fr_1fr]">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between gap-3">
                <CardTitle>{t("monthlyAiAllowances")}</CardTitle>
                <Badge variant="outline">{t("liveData")}</Badge>
              </CardHeader>
              <CardContent className="space-y-2">
                {allowanceByCurrency.length === 0 ? (
                  <p className="text-sm text-muted-foreground">{t("emptyAllowances")}</p>
                ) : allowanceByCurrency.map(([currency, total]) => (
                  <div key={currency} className="flex justify-between gap-3 text-sm">
                    <span className="text-muted-foreground">{currency}</span>
                    <span className="font-medium tabular-nums">{money(total, currency, locale)}</span>
                  </div>
                ))}
              </CardContent>
            </Card>
            <Metric
              label={t("platformRemaining")}
              value={platform?.configured
                ? money(platform.remaining_usable_micros ?? 0, platformCurrency, locale)
                : "—"}
              detail={platform?.configured ? statusText(platform.status) : t("budgetAdminSetup")}
            />
            <Card>
              <CardHeader className="flex flex-row items-center justify-between gap-3">
                <CardTitle>{t("budgetWarnings")}</CardTitle>
                {platform?.status && (
                  <Badge variant={statusVariant(platform.status)}>{statusText(platform.status)}</Badge>
                )}
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                {platform && !platform.configured && (
                  <p>{t("platformBudgetNotConfigured")}</p>
                )}
                {platform?.status && platform.status !== "normal" && (
                  <p>{statusText(platform.status)} · {formatNumber((platform.usage_bps ?? 0) / 100, locale)}%</p>
                )}
                {missingBudgetCount > 0 && (
                  <p>{t("missingCafeBudgets")}: {formatNumber(missingBudgetCount, locale)}</p>
                )}
                {(!platform || (platform.configured && platform.status === "normal")) && missingBudgetCount === 0 && (
                  <p className="text-muted-foreground">{t("noBudgetWarnings")}</p>
                )}
              </CardContent>
            </Card>
          </div>

          <AdminChart
              title={t("usageByCafe")}
              data={cafeUsage}
              currency={platformCurrency}
              locale={locale}
            />

          <Card>
            <CardHeader className="flex flex-wrap flex-row items-center justify-between gap-3">
              <div>
                <CardTitle>{t("totalCafes")}</CardTitle>
                <p className="mt-1 text-sm text-muted-foreground">{t("usageByCafe")}</p>
              </div>
              <Input
                aria-label={t("cafeName")}
                placeholder={t("cafeName")}
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setPage(0);
                }}
                className="w-full sm:max-w-xs"
              />
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-start text-sm">
                  <thead className="border-b text-xs text-muted-foreground">
                    <tr>
                      <th className="px-2 py-3 font-medium">{t("cafeName")}</th>
                      <th className="px-2 py-3 font-medium">{t("planName")}</th>
                      <th className="px-2 py-3 font-medium">{t("monthlyAiAllowance")}</th>
                      <th className="px-2 py-3 font-medium">{t("aiSpend")}</th>
                      <th className="px-2 py-3 font-medium">{t("reserved")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {visibleCafes.map((cafe) => {
                      const usage = cafeUsageById.get(cafe.cafe_id);
                      return (
                      <tr key={cafe.cafe_id} className="hover:bg-muted/40">
                        <td className="px-2 py-3">
                          <span className="block font-medium">{cafe.name}</span>
                          <span className="block text-xs text-muted-foreground">{cafe.cafe_id}</span>
                        </td>
                        <td className="px-2 py-3">
                          {cafe.budget?.plan_name ?? t("budgetNotConfigured")}
                        </td>
                        <td className="whitespace-nowrap px-2 py-3 tabular-nums">
                          {cafe.budget
                            ? money(cafe.budget.monthly_allowance_micros, cafe.budget.billing_currency, locale)
                            : "—"}
                        </td>
                        <td className="whitespace-nowrap px-2 py-3 tabular-nums">
                          {platform?.configured && usage
                            ? money(usage.spent_micros, platformCurrency, locale)
                            : "—"}
                        </td>
                        <td className="whitespace-nowrap px-2 py-3 tabular-nums">
                          {platform?.configured && usage
                            ? money(usage.reserved_micros, platformCurrency, locale)
                            : "—"}
                        </td>
                      </tr>
                      );
                    })}
                    {visibleCafes.length === 0 && (
                      <tr>
                        <td colSpan={5} className="px-3 py-8 text-center text-muted-foreground">
                          {snapshot.cafes.length === 0 ? t("noCafes") : t("noCafesFound")}
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
              {pageCount > 1 && (
                <div className="flex flex-wrap items-center justify-end gap-3">
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setPage((value) => Math.max(0, value - 1))}
                    disabled={currentPage === 0}
                  >
                    {t("previousPage")}
                  </Button>
                  <span className="min-w-24 text-center text-xs text-muted-foreground">
                    {t("pageOf")
                      .replace("{current}", String(currentPage + 1))
                      .replace("{total}", String(pageCount))}
                  </span>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))}
                    disabled={currentPage >= pageCount - 1}
                  >
                    {t("nextPage")}
                  </Button>
                </div>
                </div>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  );
}
