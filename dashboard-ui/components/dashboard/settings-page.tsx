"use client";

import { useCallback, useEffect, useState } from "react";
import { useI18n } from "@/lib/i18n";

interface CafeSettings {
  cafe_id: string;
  cafe_name: string;
  city: string;
  address: string;
  currency: string;
  time_zone: string;
  business_hours: Record<string, { closed: boolean; open?: string; close?: string }>;
  table_count: number;
  capacity: number | null;
  owner_profile: {
    owner_name: string;
    preferred_language: "ar" | "fr";
    country: string;
  };
  locations: Array<{ location_id: string; name: string }>;
}

const days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
const dayLabels = {
  mon: "weekday_mon",
  tue: "weekday_tue",
  wed: "weekday_wed",
  thu: "weekday_thu",
  fri: "weekday_fri",
  sat: "weekday_sat",
  sun: "weekday_sun",
} as const;

export function SettingsPage() {
  const { t, setLocale } = useI18n();
  const [settings, setSettings] = useState<CafeSettings | null>(null);
  const [cafeId, setCafeId] = useState<string | null>(null);
  const [locationNames, setLocationNames] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    const stateResponse = await fetch("/api/onboarding", {
      cache: "no-store",
      signal,
    });
    const state = (await stateResponse.json()) as {
      cafe_id?: string | null;
      error?: string;
    };
    if (!stateResponse.ok || !state.cafe_id) {
      throw new Error(state.error ?? t("settingsLoadError"));
    }
    const response = await fetch(
      `/api/settings?cafe_id=${encodeURIComponent(state.cafe_id)}`,
      { cache: "no-store", signal },
    );
    const payload = (await response.json()) as {
      settings?: CafeSettings;
      error?: string;
    };
    if (!response.ok || !payload.settings) {
      throw new Error(payload.error ?? t("settingsLoadError"));
    }
    if (!signal?.aborted) {
      setCafeId(state.cafe_id);
      setSettings(payload.settings);
      setLocationNames(payload.settings.locations.map((location) => location.name));
      setError(null);
    }
  }, [t]);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.resolve()
      .then(() => load(controller.signal))
      .catch((caught: unknown) => {
        if (!controller.signal.aborted) {
          setError(caught instanceof Error ? caught.message : t("settingsLoadError"));
        }
      });
    return () => controller.abort();
  }, [load, t]);

  const updateHours = (
    day: typeof days[number],
    field: "closed" | "open" | "close",
    value: string | boolean,
  ) => {
    setSettings((current) => {
      if (!current) return current;
      const previous = current.business_hours[day] ?? {
        closed: false,
        open: "09:00",
        close: "18:00",
      };
      return {
        ...current,
        business_hours: {
          ...current.business_hours,
          [day]: { ...previous, [field]: value },
        },
      };
    });
  };

  const save = async () => {
    if (!settings || !cafeId) return;
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const response = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cafe_id: cafeId,
          owner_profile: settings.owner_profile,
          settings: {
            cafe_name: settings.cafe_name,
            city: settings.city,
            address: settings.address,
            currency: settings.currency,
            time_zone: settings.time_zone,
            business_hours: settings.business_hours,
            table_count: settings.table_count,
            capacity: settings.capacity,
            location_names: locationNames,
          },
        }),
      });
      const payload = (await response.json()) as {
        settings?: CafeSettings;
        error?: string;
      };
      if (!response.ok || !payload.settings) {
        throw new Error(payload.error ?? t("settingsSaveError"));
      }
      setSettings(payload.settings);
      setLocationNames(payload.settings.locations.map((location) => location.name));
      setLocale(payload.settings.owner_profile.preferred_language);
      setSaved(true);
      window.dispatchEvent(new Event("cafe-locations-changed"));
      window.dispatchEvent(new Event("cafe-profile-changed"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("settingsSaveError"));
    } finally {
      setBusy(false);
    }
  };

  const update = <K extends keyof CafeSettings>(
    key: K,
    value: CafeSettings[K],
  ) => {
    setSettings((current) => current ? { ...current, [key]: value } : current);
  };

  if (!settings) {
    return (
      <section className="rounded-xl border bg-card p-5 text-sm text-muted-foreground">
        {error ?? t("loading")}
      </section>
    );
  }

  return (
    <section className="space-y-5">
      {error && (
        <p className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive" role="alert">
          {error}
        </p>
      )}
      {saved && (
        <p className="rounded-lg border border-success/30 bg-success/5 px-4 py-3 text-sm text-success" role="status">
          {t("settingsSaved")}
        </p>
      )}
      <div className="rounded-xl border bg-card p-5 sm:p-6">
        <h2 className="font-semibold">{t("ownerProfile")}</h2>
        <div className="mt-4 grid gap-4 sm:grid-cols-3">
          <label className="grid gap-2 text-sm">
            {t("ownerName")}
            <input value={settings.owner_profile.owner_name} maxLength={128} onChange={(event) => update("owner_profile", { ...settings.owner_profile, owner_name: event.target.value })} className="h-10 rounded-md border bg-background px-3" />
          </label>
          <label className="grid gap-2 text-sm">
            {t("preferredLanguage")}
            <select value={settings.owner_profile.preferred_language} onChange={(event) => update("owner_profile", { ...settings.owner_profile, preferred_language: event.target.value as "ar" | "fr" })} className="h-10 rounded-md border bg-background px-3">
              <option value="ar">{t("arabic")}</option>
              <option value="fr">{t("french")}</option>
            </select>
          </label>
          <label className="grid gap-2 text-sm">
            {t("country")}
            <input value={settings.owner_profile.country} maxLength={80} onChange={(event) => update("owner_profile", { ...settings.owner_profile, country: event.target.value })} className="h-10 rounded-md border bg-background px-3" />
          </label>
        </div>
      </div>
      <div className="rounded-xl border bg-card p-5 sm:p-6">
        <h2 className="font-semibold">{t("cafeInformation")}</h2>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          {([
            ["cafe_name", t("cafeName")],
            ["city", t("city")],
            ["address", t("address")],
            ["currency", t("currency")],
            ["time_zone", t("timeZone")],
          ] as const).map(([key, label]) => (
            <label key={key} className="grid gap-2 text-sm">
              {label}
              <input
                value={settings[key]}
                maxLength={key === "address" ? 256 : key === "currency" ? 3 : key === "time_zone" ? 64 : 128}
                onChange={(event) => update(key, key === "currency" ? event.target.value.toUpperCase() : event.target.value)}
                className="h-10 rounded-md border bg-background px-3"
              />
            </label>
          ))}
          <label className="grid gap-2 text-sm">
            {t("tables")}
            <input type="number" min={0} value={settings.table_count} onChange={(event) => update("table_count", Number(event.target.value))} className="h-10 rounded-md border bg-background px-3" />
          </label>
          <label className="grid gap-2 text-sm">
            {t("capacity")}
            <input type="number" min={1} value={settings.capacity ?? ""} onChange={(event) => update("capacity", event.target.value ? Number(event.target.value) : null)} className="h-10 rounded-md border bg-background px-3" />
          </label>
        </div>
        <div className="mt-5 grid gap-4 sm:grid-cols-2">
          {locationNames.map((name, index) => (
            <label key={settings.locations[index]?.location_id ?? index} className="grid gap-2 text-sm">
              {t("location")} {index + 1}
              <input value={name} maxLength={128} onChange={(event) => setLocationNames((previous) => previous.map((item, current) => current === index ? event.target.value : item))} className="h-10 rounded-md border bg-background px-3" />
            </label>
          ))}
        </div>
        <button
          type="button"
          onClick={() => setLocationNames((previous) => [...previous, ""])}
          className="mt-3 h-9 rounded-md border px-3 text-sm font-medium"
        >
          {t("addLocation")}
        </button>
        <div className="mt-6">
          <h3 className="text-sm font-semibold">{t("businessHours")}</h3>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {days.map((day) => {
              const hours = settings.business_hours[day] ?? {
                closed: false,
                open: "09:00",
                close: "18:00",
              };
              return (
                <div key={day} className="flex flex-wrap items-center gap-2 rounded-lg border p-3">
                  <span className="min-w-20 text-sm font-medium">{t(dayLabels[day])}</span>
                  <label className="flex items-center gap-2 text-xs">
                    <input type="checkbox" checked={hours.closed} onChange={(event) => updateHours(day, "closed", event.target.checked)} />
                    {t("closed")}
                  </label>
                  {!hours.closed && (
                    <>
                      <input type="time" value={hours.open ?? "09:00"} aria-label={`${t(dayLabels[day])} ${t("openingTime")}`} onChange={(event) => updateHours(day, "open", event.target.value)} className="h-9 min-w-0 flex-1 rounded-md border bg-background px-2 text-sm" />
                      <input type="time" value={hours.close ?? "18:00"} aria-label={`${t(dayLabels[day])} ${t("closingTime")}`} onChange={(event) => updateHours(day, "close", event.target.value)} className="h-9 min-w-0 flex-1 rounded-md border bg-background px-2 text-sm" />
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
      <div className="flex justify-end">
        <button type="button" disabled={busy} onClick={() => void save()} className="h-10 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground disabled:opacity-50">
          {busy ? t("saving") : t("saveSettings")}
        </button>
      </div>
    </section>
  );
}
