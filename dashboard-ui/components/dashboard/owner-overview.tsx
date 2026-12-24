"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useI18n } from "@/lib/i18n";
import { formatNumber } from "@/lib/format";

interface LocationSummary {
  location_id: string;
  name: string;
  status: string;
  data_status: "local_data" | "not_connected";
  metrics: {
    customers: {
      entries: number | null;
      exits: number | null;
      live_occupancy: number | null;
    } | null;
    finance: {
      net_sales_cents: number;
      completed_orders: number;
    } | null;
    operations: {
      average_service_seconds: number | null;
    } | null;
  } | null;
}

interface CafeSummary {
  cafe_id: string;
  name: string;
  subscription: {
    plan: string;
    status: string;
    billing_provider: string | null;
  };
  locations: LocationSummary[];
}

interface OwnerOverviewData {
  deployment_mode: string;
  authentication: string;
  billing: string;
  plan_options: Array<{ id: string; name: string; price: number | null }>;
  cafes: CafeSummary[];
  camera_zones: Array<{
    location_id: string;
    camera_id: string;
    name: string;
    occupancy: number;
    updated_at: string;
  }>;
}

interface OwnerOverviewProps {
  date: string;
}

async function getError(response: Response, fallback: string): Promise<Error> {
  const payload = await response.json();
  return new Error(typeof payload.error === "string" ? payload.error : fallback);
}

export function OwnerOverview({ date }: OwnerOverviewProps) {
  const { t, locale } = useI18n();
  const [overview, setOverview] = useState<OwnerOverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cafeName, setCafeName] = useState("");
  const [firstLocationName, setFirstLocationName] = useState("");
  const [locationNames, setLocationNames] = useState<Record<string, string>>({});

  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await fetch(
        `/api/owner/overview?date=${encodeURIComponent(date)}`,
        { signal },
      );
      if (!response.ok) throw await getError(response, t("ownerLoadError"));
      const payload = (await response.json()) as OwnerOverviewData;
      if (!signal?.aborted) {
        setOverview(payload);
        setError(null);
      }
    } catch (caught) {
      if (!signal?.aborted) {
        setError(caught instanceof Error ? caught.message : t("ownerLoadError"));
      }
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [date, t]);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.resolve().then(() => load(controller.signal));
    const timer = window.setInterval(() => void load(controller.signal), 30000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [load]);

  const createCafe = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/cafes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: cafeName,
          first_location_name: firstLocationName,
        }),
      });
      if (!response.ok) throw await getError(response, t("addCafeError"));
      setCafeName("");
      setFirstLocationName("");
      await load();
      window.dispatchEvent(new Event("cafe-locations-changed"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("addCafeError"));
    } finally {
      setBusy(false);
    }
  };

  const createLocation = async (
    event: FormEvent<HTMLFormElement>,
    cafeId: string,
  ) => {
    event.preventDefault();
    const name = locationNames[cafeId]?.trim();
    if (!name) return;
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/locations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cafe_id: cafeId, name }),
      });
      if (!response.ok) throw await getError(response, t("addLocationError"));
      setLocationNames((previous) => ({ ...previous, [cafeId]: "" }));
      await load();
      window.dispatchEvent(new Event("cafe-locations-changed"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("addLocationError"));
    } finally {
      setBusy(false);
    }
  };

  const changePlan = async (cafeId: string, plan: string) => {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(
        `/api/cafes/${encodeURIComponent(cafeId)}/plan`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plan }),
        },
      );
      if (!response.ok) throw await getError(response, t("planError"));
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("planError"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section id="owner" className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">{t("ownerWorkspace")}</h2>
          <p className="text-sm text-muted-foreground">
            {t("ownerDescription")}
          </p>
        </div>
        <span className="rounded-md border border-warning/20 bg-warning/5 px-3 py-1.5 text-sm font-medium text-warning">
          {t("demoNoLoginBilling")}
        </span>
      </div>
      {error && (
        <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive" role="alert">
          {error}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(240px,1fr)]">
        <div className="space-y-3">
          {overview?.cafes.map((cafe) => (
            <article key={cafe.cafe_id} className="rounded-xl border bg-card p-4 sm:p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h3 className="font-semibold">{cafe.name}</h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {t("plan")}: {cafe.subscription.plan} · {t("demo")}
                    {cafe.subscription.billing_provider
                      ? ` · ${cafe.subscription.billing_provider}`
                      : ""}
                  </p>
                  <label className="mt-3 flex flex-wrap items-center gap-2 text-sm">
                      {t("demoPlan")}
                      <select
                        value={cafe.subscription.plan}
                        disabled={busy}
                        onChange={(event) =>
                          void changePlan(cafe.cafe_id, event.target.value)
                        }
                        className="h-8 rounded-md border bg-background px-2"
                        aria-label={`Demo subscription plan for ${cafe.name}`}
                      >
                        {overview?.plan_options.map((plan) => (
                          <option key={plan.id} value={plan.id}>
                            {plan.id === "starter" ? t("planStarter") : plan.id === "growth" ? t("planGrowth") : t("planEnterprise")}
                          </option>
                        ))}
                      </select>
                  </label>
                </div>
                <span className="text-xs text-muted-foreground">
                  {formatNumber(cafe.locations.length, locale)}{" "}
                  {t("locationsCount")}
                </span>
              </div>
              <div className="mt-3 space-y-3">
                {cafe.locations.map((location) => (
                  <div key={location.location_id} className="rounded-lg border-s-2 border-border bg-muted/30 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="font-medium">{location.name}</p>
                      <span className="text-xs text-muted-foreground">
                        {location.data_status === "local_data"
                          ? t("localDataConnected")
                                      : t("noDataSource")}
                      </span>
                    </div>
                    {location.metrics?.customers && (
                      <div className="mt-2 grid grid-cols-2 gap-3 text-sm xl:grid-cols-4">
                        {location.metrics.customers.entries !== null && (
                          <span>{t("entries")}: {formatNumber(location.metrics.customers.entries, locale)}</span>
                        )}
                        {location.metrics.customers.live_occupancy !== null && (
                          <span>{t("insideNow")}: {formatNumber(location.metrics.customers.live_occupancy, locale)}</span>
                        )}
                      </div>
                    )}
                    {location.metrics?.finance && (
                      <div className="mt-2 grid grid-cols-2 gap-3 text-sm xl:grid-cols-4">
                        <span>{t("orders")}: {formatNumber(location.metrics.finance.completed_orders, locale)}</span>
                        <span>
                          {t("netSales")}:{" "}
                          {formatNumber(
                            location.metrics.finance.net_sales_cents / 100,
                            locale,
                            { minimumFractionDigits: 2, maximumFractionDigits: 2 },
                          )}
                        </span>
                      </div>
                    )}
                    {(!location.metrics
                      || (!location.metrics.customers && !location.metrics.finance)) && (
                        <p className="mt-2 text-xs text-muted-foreground">
                          {t("connectDataSource")}
                        </p>
                      )}
                  </div>
                ))}
              </div>
              <form
                onSubmit={(event) => void createLocation(event, cafe.cafe_id)}
                className="mt-3 flex flex-wrap gap-2"
              >
                <input
                  value={locationNames[cafe.cafe_id] ?? ""}
                  onChange={(event) =>
                    setLocationNames((previous) => ({
                      ...previous,
                      [cafe.cafe_id]: event.target.value,
                    }))
                  }
                  placeholder={t("newLocation")}
                  aria-label={`${t("newLocation")} · ${cafe.name}`}
                  className="h-9 min-w-0 flex-1 rounded-md border bg-background px-3 text-sm"
                  maxLength={128}
                  required
                />
                <button
                  type="submit"
                  disabled={busy}
                  className="h-9 rounded-md border px-3 text-sm disabled:opacity-50"
                >
                  {t("addLocation")}
                </button>
              </form>
            </article>
          ))}
          {!overview?.cafes.length && !loading && (
            <p className="text-sm text-muted-foreground">{t("noCafes")}</p>
          )}
        </div>
        <div className="space-y-4">
          <form onSubmit={(event) => void createCafe(event)} className="grid gap-3 rounded-xl border bg-card p-4">
            <h3 className="font-medium">{t("addCafe")}</h3>
            <input
              value={cafeName}
              onChange={(event) => setCafeName(event.target.value)}
              placeholder={t("cafeName")}
              aria-label={t("cafeName")}
              className="h-9 rounded-md border bg-background px-3 text-sm"
              maxLength={128}
              required
            />
            <input
              value={firstLocationName}
              onChange={(event) => setFirstLocationName(event.target.value)}
              placeholder={t("firstLocation")}
              aria-label={t("firstLocation")}
              className="h-9 rounded-md border bg-background px-3 text-sm"
              maxLength={128}
              required
            />
            <button
              type="submit"
              disabled={busy}
              className="h-9 rounded-md bg-primary px-3 text-sm font-medium text-primary-foreground disabled:opacity-50"
            >
              {t("addCafeLocation")}
            </button>
          </form>
          <div className="rounded-xl border bg-card p-4">
            <h3 className="font-medium">{t("subscriptionPlans")}</h3>
            <p className="mt-1 text-xs text-muted-foreground">
              {t("noCheckout")}
            </p>
            <ul className="mt-3 space-y-2 text-sm">
              {overview?.plan_options.map((plan) => (
                <li key={plan.id} className="flex justify-between gap-3">
                  <span>{plan.id === "starter" ? t("planStarter") : plan.id === "growth" ? t("planGrowth") : t("planEnterprise")}</span>
                  <span className="text-muted-foreground">{t("notPriced")}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-xl border bg-card p-4">
            <h3 className="font-medium">{t("cameraMonitoring")}</h3>
            {overview?.camera_zones.length ? (
              <ul className="mt-2 space-y-2 text-sm">
                {overview.camera_zones.map((zone) => (
                  <li key={`${zone.location_id}-${zone.camera_id}-${zone.name}`} className="flex justify-between gap-3">
                    <span>{zone.name} · {zone.location_id}</span>
                    <span>
                      {formatNumber(zone.occupancy, locale)} {t("people")} ·{" "}
                      {zone.camera_id}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-1 text-xs text-muted-foreground">
                {t("noCameraFeed")}
              </p>
            )}
          </div>
        </div>
      </div>
      {loading && <p className="text-xs text-muted-foreground">{t("refreshing")}</p>}
      <p className="text-xs text-muted-foreground">
        {t("localPrototypeWarning")}
      </p>
    </section>
  );
}
