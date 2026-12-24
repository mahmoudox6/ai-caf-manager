"use client";

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type ReactNode,
} from "react";
import { motion, useReducedMotion } from "motion/react";
import { HugeiconsIcon } from "@hugeicons/react";
import {
  ArtificialIntelligence01Icon,
  Camera01Icon,
  Restaurant01Icon,
  ShoppingBag01Icon,
} from "@hugeicons/core-free-icons";
import { useI18n } from "@/lib/i18n";

interface CafeLocation {
  location_id: string;
  name: string;
}

interface OwnerProfile {
  owner_name: string;
  preferred_language: "ar" | "fr";
  country: string;
  selected_cafe_id: string | null;
}

interface CafePreferences {
  city: string;
  address: string;
  currency: string;
  time_zone: string;
  business_hours: Record<string, { closed: boolean; open?: string; close?: string }>;
  table_count: number;
  capacity: number | null;
  location_count: number;
}

export interface OnboardingState {
  cafes: Array<{ cafe_id: string; name: string }>;
  cafe_id: string | null;
  cafe_name: string | null;
  cafe_selection_required: boolean;
  owner_profile: OwnerProfile;
  settings: CafePreferences | null;
  locations: CafeLocation[];
  current_step: number;
  completed: boolean;
  integrations: Record<string, "not_configured" | "configured" | "deferred" | "unavailable">;
  source_readiness: Record<string, boolean>;
  google_auth_configured: boolean;
}

interface OnboardingFlowProps {
  state: OnboardingState;
  resumeRequested?: boolean;
  onStateChange: (state: OnboardingState) => void;
  onContinueLater: () => void;
  onComplete: () => void;
  reload: (cafeId?: string) => Promise<OnboardingState>;
}

type BusinessHours = CafePreferences["business_hours"];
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
const stepNames = [
  "onboardingStepOwner",
  "onboardingStepCafe",
  "onboardingStepConfiguration",
  "onboardingStepCameras",
  "onboardingStepPos",
  "onboardingStepAi",
  "onboardingStepReview",
] as const;

async function postJson<T>(path: string, value: unknown): Promise<T> {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(value),
  });
  const payload = (await response.json()) as T & { error?: string };
  if (!response.ok) {
    throw new Error(payload.error ?? "Request failed");
  }
  return payload;
}

function isPosPayload(value: unknown): value is {
  source: string;
  orders?: unknown[];
  payments?: unknown[];
  refunds?: unknown[];
} {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const payload = value as Record<string, unknown>;
  return typeof payload.source === "string"
    && (payload.orders === undefined || Array.isArray(payload.orders))
    && (payload.payments === undefined || Array.isArray(payload.payments))
    && (payload.refunds === undefined || Array.isArray(payload.refunds));
}

function isCatalogProducts(value: unknown): boolean {
  return Array.isArray(value)
    && value.length <= 500
    && value.every((product) => {
      if (typeof product !== "object" || product === null || Array.isArray(product)) {
        return false;
      }
      const item = product as Record<string, unknown>;
      return typeof item.id === "string"
        && typeof item.name === "string"
        && typeof item.category === "string"
        && Number.isSafeInteger(item.price_cents)
        && (item.active === undefined || typeof item.active === "boolean")
        && (item.reference_images === undefined
          || (Array.isArray(item.reference_images)
            && item.reference_images.every((image) => typeof image === "string")));
    });
}

function panelClass(extra = "") {
  return `rounded-2xl border bg-card p-5 shadow-sm sm:p-7 ${extra}`;
}

function Field({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <label className="grid gap-2 text-sm font-medium">
      {label}
      {children}
    </label>
  );
}

function TextInput(props: React.ComponentProps<"input">) {
  return (
    <input
      {...props}
      className={`h-11 w-full rounded-lg border bg-background px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring ${props.className ?? ""}`}
    />
  );
}

export function OnboardingFlow({
  state,
  resumeRequested = false,
  onStateChange,
  onContinueLater,
  onComplete,
  reload,
}: OnboardingFlowProps) {
  const { t, locale, setLocale, direction } = useI18n();
  const reducedMotion = useReducedMotion();
  const [stage, setStage] = useState<"welcome" | "wizard">(
    resumeRequested ? "wizard" : "welcome",
  );
  const [step, setStep] = useState(state.current_step || 1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [ownerName, setOwnerName] = useState(state.owner_profile.owner_name);
  const [language, setLanguage] = useState<"ar" | "fr">(
    state.owner_profile.preferred_language || locale,
  );
  const [country, setCountry] = useState(state.owner_profile.country);
  const [cafeName, setCafeName] = useState(state.cafe_name ?? "");
  const [city, setCity] = useState(state.settings?.city ?? "");
  const [address, setAddress] = useState(state.settings?.address ?? "");
  const [currency, setCurrency] = useState(state.settings?.currency ?? "MAD");
  const [timeZone, setTimeZone] = useState(
    state.settings?.time_zone ?? "Africa/Casablanca",
  );
  const [businessHours, setBusinessHours] = useState<BusinessHours>(
    state.settings?.business_hours ?? {},
  );
  const [tableCount, setTableCount] = useState(
    state.settings?.table_count ?? 0,
  );
  const [capacity, setCapacity] = useState(
    state.settings?.capacity?.toString() ?? "",
  );
  const [locationCount, setLocationCount] = useState(
    Math.max(state.locations.length, state.settings?.location_count ?? 1),
  );
  const [locationNames, setLocationNames] = useState(
    state.locations.map((location) => location.name),
  );
  const [selectedCafe, setSelectedCafe] = useState(
    state.cafe_id ?? state.cafes[0]?.cafe_id ?? "",
  );
  const [posMessage, setPosMessage] = useState<string | null>(null);
  const [catalogMessage, setCatalogMessage] = useState<string | null>(null);
  const [productName, setProductName] = useState("");
  const [productCategory, setProductCategory] = useState("");
  const [productPrice, setProductPrice] = useState("");
  const posInput = useRef<HTMLInputElement>(null);
  const catalogInput = useRef<HTMLInputElement>(null);

  const locationId = state.locations[0]?.location_id;
  const currentCafeName = cafeName || state.cafe_name || "";

  useEffect(() => {
    setLocale(language);
  }, [language, setLocale]);

  const updateState = (next: OnboardingState) => {
    onStateChange(next);
    setOwnerName(next.owner_profile.owner_name);
    setLanguage(next.owner_profile.preferred_language);
    setCountry(next.owner_profile.country);
    setCafeName(next.cafe_name ?? "");
    setCity(next.settings?.city ?? "");
    setAddress(next.settings?.address ?? "");
    setCurrency(next.settings?.currency ?? "MAD");
    setTimeZone(next.settings?.time_zone ?? "Africa/Casablanca");
    setBusinessHours(next.settings?.business_hours ?? {});
    setTableCount(next.settings?.table_count ?? 0);
    setCapacity(next.settings?.capacity?.toString() ?? "");
    setLocationCount(Math.max(next.locations.length, next.settings?.location_count ?? 1));
    setLocationNames(next.locations.map((location) => location.name));
  };

  const stepData = (requestedStep: number): Record<string, unknown> => {
    if (requestedStep === 1) {
      return {
        owner_name: ownerName,
        preferred_language: language,
        country,
      };
    }
    if (requestedStep === 2) {
      return {
        cafe_name: cafeName,
        city,
        address,
        currency,
        time_zone: timeZone,
        business_hours: businessHours,
      };
    }
    if (requestedStep === 3) {
      return {
        table_count: tableCount,
        capacity: capacity.trim() ? Number(capacity) : null,
        location_count: locationCount,
        location_names: locationNames.slice(0, locationCount),
      };
    }
    if (requestedStep === 4) {
      return {
        integrations: Object.fromEntries(
          ["entrance_camera", "seating_zones", "ai_sales_cameras"].map((key) => [
            key,
            state.source_readiness[key] ? "configured" : "deferred",
          ]),
        ),
      };
    }
    if (requestedStep === 5) {
      return {
        integrations: Object.fromEntries(
          ["pos", "product_catalog"].map((key) => [
            key,
            state.source_readiness[key] ? "configured" : "deferred",
          ]),
        ),
      };
    }
    return {
      integrations: {
        ai_sales_monitor: state.source_readiness.ai_sales_monitor
          ? "configured"
          : "deferred",
        ai_assistant: state.source_readiness.ai_assistant
          ? "configured"
          : "deferred",
        automatic_alerts: "configured",
        ai_accuracy_dashboard: "unavailable",
      },
    };
  };

  const saveStep = async (
    requestedStep: number,
    nextStep: number,
  ): Promise<OnboardingState | null> => {
    if (!state.cafe_id) return null;
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const next = await postJson<OnboardingState>("/api/onboarding/step", {
        cafe_id: state.cafe_id,
        step: requestedStep,
        next_step: nextStep,
        data: stepData(requestedStep),
      });
      updateState(next);
      setSaved(true);
      return next;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("onboardingError"));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const selectCafe = async (cafeId: string): Promise<OnboardingState | null> => {
    setBusy(true);
    setError(null);
    try {
      const next = await postJson<OnboardingState>(
        "/api/onboarding/select-cafe",
        { cafe_id: cafeId },
      );
      if (next.locations[0]?.location_id) {
        window.sessionStorage.setItem(
          "cafe-onboarding-location",
          next.locations[0].location_id,
        );
      }
      updateState(next);
      setSelectedCafe(cafeId);
      return next;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("onboardingError"));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const startSetup = async (returning: boolean) => {
    if (state.cafe_selection_required && !selectedCafe) {
      setError(t("onboardingSelectCafe"));
      return;
    }
    let selectedState = state;
    if (selectedCafe && state.cafe_id !== selectedCafe) {
      const next = await selectCafe(selectedCafe);
      if (!next) return;
      selectedState = next;
    }
    if (returning && selectedState.completed) {
      onComplete();
      return;
    }
    if (!returning && selectedState.completed) {
      setError(t("onboardingCafeAlreadySetUp"));
      return;
    }
    setStage("wizard");
    setStep(returning ? selectedState.current_step || 1 : 1);
  };

  const saveAndAdvance = async () => {
    if (step < 7) {
      const resumeAt = state.current_step === 7 ? 7 : step + 1;
      const next = await saveStep(step, resumeAt);
      if (next) setStep(resumeAt);
    }
  };

  const continueLater = async () => {
    if (step === 7) {
      onContinueLater();
      return;
    }
    const saved = await saveStep(
      step,
      state.current_step === 7 ? 7 : step,
    );
    if (saved) {
      onContinueLater();
    }
  };

  const finish = async () => {
    if (!state.cafe_id) return;
    setBusy(true);
    setError(null);
    try {
      const next = await postJson<OnboardingState>(
        "/api/onboarding/complete",
        { cafe_id: state.cafe_id },
      );
      updateState(next);
      onComplete();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("onboardingError"));
    } finally {
      setBusy(false);
    }
  };

  const importPos = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file || !locationId) return;
    setError(null);
    setPosMessage(null);
    setBusy(true);
    try {
      const payload: unknown = JSON.parse(await file.text());
      if (!isPosPayload(payload)) throw new Error(t("invalidPosFile"));
      await postJson("/api/pos/import", {
        ...payload,
        location_id: locationId,
      });
      setPosMessage(t("posImported"));
      updateState(await reload(state.cafe_id ?? undefined));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("posImportError"));
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  };

  const importCatalog = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file || !locationId) return;
    setError(null);
    setCatalogMessage(null);
    setBusy(true);
    try {
      const parsed: unknown = JSON.parse(await file.text());
      const products = typeof parsed === "object" && parsed !== null
        && !Array.isArray(parsed)
        ? (parsed as Record<string, unknown>).products
        : null;
      if (!isCatalogProducts(products)) {
        throw new Error(t("catalogFormat"));
      }
      await postJson("/api/ai-sales/catalog/import", {
        location_id: locationId,
        products,
      });
      setCatalogMessage(t("catalogImported"));
      updateState(await reload(state.cafe_id ?? undefined));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("aiSalesCatalogError"));
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  };

  const createProduct = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!locationId) return;
    const price = /^\d+(?:\.\d{1,2})?$/.test(productPrice)
      ? Math.round(Number(productPrice) * 100)
      : Number.NaN;
    if (!productName.trim() || !productCategory.trim() || !Number.isSafeInteger(price)) {
      setError(t("invalidProductData"));
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await postJson("/api/sales/products", {
        location_id: locationId,
        name: productName.trim(),
        category: productCategory.trim(),
        unit_price_cents: price,
      });
      setProductName("");
      setProductCategory("");
      setProductPrice("");
      setCatalogMessage(t("productCreated"));
      updateState(await reload(state.cafe_id ?? undefined));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("aiSalesCatalogError"));
    } finally {
      setBusy(false);
    }
  };

  const review = useMemo(
    () => [
      [t("ownerName"), ownerName],
      [t("country"), country],
      [t("cafeName"), currentCafeName],
      [t("city"), city],
      [t("address"), address || "—"],
      [t("currency"), currency],
      [t("timeZone"), timeZone],
      [
        t("businessHours"),
        days
          .filter((day) => businessHours[day] && !businessHours[day].closed)
          .map((day) => t(dayLabels[day]))
          .join(", ") || t("notConfigured"),
      ],
      [t("tables"), tableCount.toString()],
      [t("capacity"), capacity || t("notConfigured")],
      [t("locationCount"), locationNames.slice(0, locationCount).join(", ")],
    ],
    [
      address,
      businessHours,
      capacity,
      city,
      country,
      currency,
      currentCafeName,
      locationCount,
      locationNames,
      ownerName,
      t,
      tableCount,
      timeZone,
    ],
  );

  const changeHours = (
    day: typeof days[number],
    field: "closed" | "open" | "close",
    value: string | boolean,
  ) => {
    setBusinessHours((previous) => {
      const current = previous[day] ?? {
        closed: false,
        open: "09:00",
        close: "18:00",
      };
      return {
        ...previous,
        [day]: { ...current, [field]: value },
      };
    });
  };

  const changeLocationCount = (value: string) => {
    const nextCount = Math.min(
      100,
      Math.max(state.locations.length, Number(value) || 1),
    );
    setLocationCount(nextCount);
    setLocationNames((previous) => {
      if (previous.length >= nextCount) return previous.slice(0, nextCount);
      return [
        ...previous,
        ...Array.from(
          { length: nextCount - previous.length },
          (_, index) => `${t("location")} ${previous.length + index + 1}`,
        ),
      ];
    });
  };

  const openDashboardSection = async (section: string) => {
    const saved = await saveStep(
      step,
      state.current_step === 7 ? 7 : step,
    );
    if (!saved) return;
    onContinueLater();
    window.history.pushState(null, "", `#${section}`);
    window.dispatchEvent(new Event("hashchange"));
  };

  const buttonClass =
    "inline-flex min-h-11 items-center justify-center rounded-lg px-4 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50";

  return (
    <main
      dir={direction}
      className="min-h-svh bg-muted/35 px-4 py-6 sm:px-8 sm:py-10"
    >
      <div className="mx-auto flex w-full max-w-4xl flex-col gap-5">
        <header className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <span className="grid size-11 place-items-center rounded-xl bg-primary text-primary-foreground">
              <HugeiconsIcon icon={Restaurant01Icon} className="size-6" />
            </span>
            <div>
              <p className="font-semibold">{t("appName")}</p>
              <p className="text-xs text-muted-foreground">{t("onboardingIntro")}</p>
            </div>
          </div>
          <label className="sr-only" htmlFor="onboarding-language">
            {t("language")}
          </label>
          <select
            id="onboarding-language"
            value={language}
            onChange={(event) => {
              const next = event.target.value as "ar" | "fr";
              setLanguage(next);
              setLocale(next);
            }}
            className="h-10 rounded-lg border bg-background px-3 text-sm"
          >
            <option value="ar">{t("arabic")}</option>
            <option value="fr">{t("french")}</option>
          </select>
        </header>

        {error && (
          <p
            className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive"
            role="alert"
          >
            {error}
          </p>
        )}

        {stage === "welcome" ? (
          <section className={`${panelClass()} space-y-6`}>
            <div className="max-w-2xl">
              <p className="text-sm font-medium text-primary">{t("appName")}</p>
              <h1 className="mt-2 text-3xl font-semibold leading-tight sm:text-4xl">
                {t("onboardingWelcome")}
              </h1>
              <p className="mt-3 text-sm leading-6 text-muted-foreground sm:text-base">
                {t("onboardingIntro")}
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <button
                type="button"
                onClick={() => void startSetup(false)}
                disabled={busy}
                className="rounded-xl border bg-background p-5 text-start transition-colors hover:border-primary/50 hover:bg-primary/[0.03]"
              >
                <span className="block font-semibold">{t("onboardingNewOwner")}</span>
                <span className="mt-2 block text-sm text-muted-foreground">
                  {t("onboardingNewOwnerDescription")}
                </span>
              </button>
              <div className="rounded-xl border bg-background p-5">
                <p className="font-semibold">{t("onboardingReturning")}</p>
                <p className="mt-2 text-sm text-muted-foreground">
                  {t("onboardingReturningDescription")}
                </p>
                {state.cafes.length > 1 && (
                  <Field label={t("onboardingSelectCafe")}>
                    <select
                      value={selectedCafe}
                      onChange={(event) => setSelectedCafe(event.target.value)}
                      className="h-10 rounded-lg border bg-background px-3"
                    >
                      <option value="">{t("onboardingSelectCafe")}</option>
                      {state.cafes.map((cafe) => (
                        <option key={cafe.cafe_id} value={cafe.cafe_id}>
                          {cafe.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                )}
                <button
                  type="button"
                  onClick={() => void startSetup(true)}
                  disabled={busy}
                  className={`${buttonClass} mt-4 w-full bg-secondary text-secondary-foreground hover:bg-secondary/80`}
                >
                  {t("onboardingResume")}
                </button>
              </div>
            </div>
            <div className="rounded-xl border border-primary/15 bg-primary/[0.035] p-4">
              <p className="font-medium">{t("onboardingGoogleTitle")}</p>
              <p className="mt-1 text-sm text-muted-foreground">
                {t("onboardingGoogleUnavailable")}
              </p>
              <button
                type="button"
                disabled
                className={`${buttonClass} mt-3 cursor-not-allowed border bg-background text-muted-foreground`}
                aria-disabled="true"
              >
                {t("onboardingGoogleContinue")}
              </button>
            </div>
          </section>
        ) : (
          <>
            <section className={panelClass()}>
              <div className="flex flex-wrap items-end justify-between gap-3">
                <div>
                  <p className="text-sm text-muted-foreground">
                    {currentCafeName || t("onboardingWelcome")}
                  </p>
                  <h1 className="mt-1 text-2xl font-semibold">
                    {stepNames[step - 1] ? t(stepNames[step - 1]) : ""}
                  </h1>
                </div>
                <span className="text-sm text-muted-foreground">
                  {t("onboardingProgress")} · {step}/7
                </span>
              </div>
              <div
                className="mt-5 grid grid-cols-7 gap-1.5"
                aria-label={`${step}/7`}
              >
                {stepNames.map((name, index) => (
                  <div
                    key={name}
                    className={`h-1.5 rounded-full ${
                      index < step ? "bg-primary" : "bg-border"
                    }`}
                  />
                ))}
              </div>
              <nav className="mt-4 hidden grid-cols-7 gap-2 md:grid">
                {stepNames.map((name, index) => (
                  <span
                    key={name}
                    className={`truncate text-xs ${
                      index + 1 === step
                        ? "font-semibold text-primary"
                        : "text-muted-foreground"
                    }`}
                  >
                    {index + 1}. {t(name)}
                  </span>
                ))}
              </nav>
            </section>

            <motion.div
              key={step}
              initial={reducedMotion ? false : { opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: reducedMotion ? 0 : 0.18, ease: "easeOut" }}
              className="space-y-5"
            >
            {step === 1 && (
              <section className={`${panelClass()} grid gap-5 sm:grid-cols-2`}>
                <Field label={t("ownerName")}>
                  <TextInput value={ownerName} onChange={(event) => setOwnerName(event.target.value)} maxLength={128} required />
                </Field>
                <Field label={t("preferredLanguage")}>
                  <select
                    value={language}
                    onChange={(event) => {
                      const next = event.target.value as "ar" | "fr";
                      setLanguage(next);
                      setLocale(next);
                    }}
                    className="h-11 rounded-lg border bg-background px-3 text-sm"
                  >
                    <option value="ar">{t("arabic")}</option>
                    <option value="fr">{t("french")}</option>
                  </select>
                </Field>
                <Field label={t("country")}>
                  <TextInput value={country} onChange={(event) => setCountry(event.target.value)} maxLength={80} required />
                </Field>
              </section>
            )}

            {step === 2 && (
              <section className={`${panelClass()} space-y-5`}>
                <div className="grid gap-5 sm:grid-cols-2">
                  <Field label={t("cafeName")}>
                    <TextInput value={cafeName} onChange={(event) => setCafeName(event.target.value)} maxLength={128} required />
                  </Field>
                  <Field label={t("city")}>
                    <TextInput value={city} onChange={(event) => setCity(event.target.value)} maxLength={128} required />
                  </Field>
                  <Field label={t("address")}>
                    <TextInput value={address} onChange={(event) => setAddress(event.target.value)} maxLength={256} />
                  </Field>
                  <Field label={t("currency")}>
                    <TextInput value={currency} onChange={(event) => setCurrency(event.target.value.toUpperCase())} maxLength={3} required />
                  </Field>
                  <Field label={t("timeZone")}>
                    <TextInput value={timeZone} onChange={(event) => setTimeZone(event.target.value)} maxLength={64} required />
                  </Field>
                </div>
                <div>
                  <h2 className="text-sm font-semibold">{t("businessHours")}</h2>
                  <div className="mt-3 grid gap-2 sm:grid-cols-2">
                    {days.map((day) => {
                      const hours = businessHours[day] ?? {
                        closed: false,
                        open: "09:00",
                        close: "18:00",
                      };
                      return (
                        <div key={day} className="flex flex-wrap items-center gap-2 rounded-lg border p-3">
                          <span className="min-w-20 text-sm font-medium">{t(dayLabels[day])}</span>
                          <label className="flex items-center gap-2 text-xs">
                            <input
                              type="checkbox"
                              checked={hours.closed}
                              onChange={(event) => changeHours(day, "closed", event.target.checked)}
                            />
                            {t("closed")}
                          </label>
                          {!hours.closed && (
                            <>
                              <input aria-label={`${t(dayLabels[day])} ${t("openingTime")}`} type="time" value={hours.open ?? "09:00"} onChange={(event) => changeHours(day, "open", event.target.value)} className="h-9 min-w-0 flex-1 rounded-md border bg-background px-2 text-sm" />
                              <input aria-label={`${t(dayLabels[day])} ${t("closingTime")}`} type="time" value={hours.close ?? "18:00"} onChange={(event) => changeHours(day, "close", event.target.value)} className="h-9 min-w-0 flex-1 rounded-md border bg-background px-2 text-sm" />
                            </>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              </section>
            )}

            {step === 3 && (
              <section className={`${panelClass()} space-y-5`}>
                <div className="grid gap-5 sm:grid-cols-3">
                  <Field label={t("tables")}>
                    <TextInput type="number" min={0} step={1} value={tableCount} onChange={(event) => setTableCount(Number(event.target.value))} />
                  </Field>
                  <Field label={t("capacity")}>
                    <TextInput type="number" min={1} step={1} value={capacity} placeholder={t("capacityUnset")} onChange={(event) => setCapacity(event.target.value)} />
                  </Field>
                  <Field label={t("locationCount")}>
                    <TextInput type="number" min={Math.max(1, state.locations.length)} max={100} step={1} value={locationCount} onChange={(event) => changeLocationCount(event.target.value)} />
                  </Field>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  {locationNames.slice(0, locationCount).map((name, index) => (
                    <Field key={index} label={`${t("location")} ${index + 1}`}>
                      <TextInput
                        value={name}
                        onChange={(event) => setLocationNames((previous) => previous.map((item, current) => current === index ? event.target.value : item))}
                        maxLength={128}
                        required
                      />
                    </Field>
                  ))}
                </div>
                {state.locations.length > 0 && (
                  <p className="rounded-lg border bg-muted/40 p-3 text-sm text-muted-foreground">
                    {t("onboardingExistingData")}
                  </p>
                )}
              </section>
            )}

            {step === 4 && (
              <section className={`${panelClass()} space-y-5`}>
                <p className="text-sm leading-6 text-muted-foreground">{t("onboardingCameraGuide")}</p>
                <div className="grid gap-3 sm:grid-cols-3">
                  {[
                    ["entrance_camera", t("entranceCamera"), "calibration"],
                    ["seating_zones", t("seatingZones"), "calibration"],
                    ["ai_sales_cameras", t("aiSalesMonitor"), "ai-sales"],
                  ].map(([key, title, page]) => (
                    <article key={key} className="rounded-xl border p-4">
                      <div className="flex items-center gap-2">
                        <HugeiconsIcon icon={Camera01Icon} className="size-5 text-primary" />
                        <h2 className="font-medium">{title}</h2>
                      </div>
                      <p className="mt-2 text-xs text-muted-foreground">
                        {t(state.integrations[key] === "configured" ? "configured" : "notConfigured")}
                      </p>
                      <button
                        type="button"
                        onClick={() => void openDashboardSection(page)}
                        className="mt-3 text-sm font-medium text-primary underline-offset-4 hover:underline"
                      >
                        {page === "calibration" ? t("openCalibration") : t("openAiSalesSetup")}
                      </button>
                    </article>
                  ))}
                </div>
                <p className="rounded-lg border bg-muted/40 p-3 text-sm text-muted-foreground">
                  {t("onboardingCanSkip")}
                </p>
              </section>
            )}

            {step === 5 && (
              <section className={`${panelClass()} space-y-5`}>
                <p className="text-sm leading-6 text-muted-foreground">{t("onboardingPosGuide")}</p>
                {!locationId ? (
                  <p className="rounded-lg border border-destructive/40 p-3 text-sm text-destructive">
                    {t("onboardingNoLocation")}
                  </p>
                ) : (
                  <>
                    <div className="grid gap-4 sm:grid-cols-2">
                      <article className="rounded-xl border p-4">
                        <HugeiconsIcon icon={ShoppingBag01Icon} className="size-5 text-primary" />
                        <h2 className="mt-2 font-semibold">{t("importPos")}</h2>
                        <p className="mt-1 text-sm text-muted-foreground">{t("onboardingPosInstructions")}</p>
                        <input ref={posInput} type="file" accept="application/json,.json" className="sr-only" onChange={(event) => void importPos(event)} />
                        <button type="button" disabled={busy} onClick={() => posInput.current?.click()} className={`${buttonClass} mt-4 bg-primary text-primary-foreground`}>
                          {t("selectJson")}
                        </button>
                        {posMessage && <p className="mt-2 text-sm text-success" role="status">{posMessage}</p>}
                      </article>
                      <article className="rounded-xl border p-4">
                        <h2 className="font-semibold">{t("importCatalog")}</h2>
                        <p className="mt-1 text-sm text-muted-foreground">{t("catalogDescription")}</p>
                        <input ref={catalogInput} type="file" accept="application/json,.json" className="sr-only" onChange={(event) => void importCatalog(event)} />
                        <button type="button" disabled={busy} onClick={() => catalogInput.current?.click()} className={`${buttonClass} mt-4 border bg-background`}>
                          {t("importCatalog")}
                        </button>
                        {catalogMessage && <p className="mt-2 text-sm text-success" role="status">{catalogMessage}</p>}
                      </article>
                    </div>
                    <form onSubmit={(event) => void createProduct(event)} className="grid gap-3 rounded-xl border p-4 sm:grid-cols-[1fr_1fr_0.7fr_auto] sm:items-end">
                      <Field label={t("productName")}>
                        <TextInput value={productName} onChange={(event) => setProductName(event.target.value)} maxLength={128} required />
                      </Field>
                      <Field label={t("category")}>
                        <TextInput value={productCategory} onChange={(event) => setProductCategory(event.target.value)} maxLength={64} required />
                      </Field>
                      <Field label={t("unitPrice")}>
                        <TextInput inputMode="decimal" value={productPrice} onChange={(event) => setProductPrice(event.target.value)} required />
                      </Field>
                      <button type="submit" disabled={busy} className={`${buttonClass} bg-secondary text-secondary-foreground`}>
                        {t("createProduct")}
                      </button>
                    </form>
                  </>
                )}
                <p className="rounded-lg border bg-muted/40 p-3 text-sm text-muted-foreground">
                  {t("onboardingCanSkip")}
                </p>
              </section>
            )}

            {step === 6 && (
              <section className={`${panelClass()} space-y-4`}>
                <p className="text-sm leading-6 text-muted-foreground">{t("onboardingAiIntro")}</p>
                {[
                  [t("aiSalesMonitor"), t("onboardingAiSalesDescription"), "ai_sales_monitor"],
                  [t("aiAssistant"), t("onboardingAssistantDescription"), "ai_assistant"],
                  [t("alerts"), t("onboardingAlertsDescription"), "automatic_alerts"],
                  [t("aiAccuracyTitle"), t("onboardingAccuracyDescription"), "ai_accuracy_dashboard"],
                ].map(([title, description, key]) => (
                  <article key={key} className="flex items-start gap-3 rounded-xl border p-4">
                    <HugeiconsIcon icon={ArtificialIntelligence01Icon} className="mt-0.5 size-5 shrink-0 text-primary" />
                    <div>
                      <h2 className="font-semibold">{title as string}</h2>
                      <p className="mt-1 text-sm text-muted-foreground">{description as string}</p>
                      {key === "ai_accuracy_dashboard" && (
                        <p className="mt-2 text-xs font-medium text-warning">{t("unavailable")}</p>
                      )}
                    </div>
                  </article>
                ))}
              </section>
            )}

            {step === 7 && (
              <section className={`${panelClass()} space-y-5`}>
                <div>
                  <h2 className="text-lg font-semibold">{t("onboardingReviewTitle")}</h2>
                  <p className="mt-1 text-sm text-muted-foreground">{t("onboardingReviewDescription")}</p>
                </div>
                <dl className="grid gap-3 sm:grid-cols-2">
                  {review.map(([label, value]) => (
                    <div key={label} className="rounded-lg border p-3">
                      <dt className="text-xs text-muted-foreground">{label}</dt>
                      <dd className="mt-1 break-words text-sm font-medium">{value}</dd>
                    </div>
                  ))}
                </dl>
                <div className="flex flex-wrap gap-2">
                  {[1, 2, 3].map((editStep) => (
                    <button
                      key={editStep}
                      type="button"
                      className="rounded-md border px-3 py-2 text-sm font-medium"
                      onClick={() => setStep(editStep)}
                    >
                      {t("edit")} · {t(stepNames[editStep - 1])}
                    </button>
                  ))}
                </div>
                <div className="rounded-xl border bg-muted/35 p-4">
                  <h3 className="font-semibold">{t("onboardingOptionalChecklist")}</h3>
                  <p className="mt-1 text-sm text-muted-foreground">
                    {t("onboardingOptionalChecklistDescription")}
                  </p>
                </div>
              </section>
            )}
            </motion.div>

            <footer className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex gap-2">
                {step > 1 && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setStep(step - 1)}
                    className={`${buttonClass} border bg-background`}
                  >
                    {t("back")}
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void continueLater()}
                  className={`${buttonClass} border bg-background text-muted-foreground`}
                >
                  {t("saveContinueLater")}
                </button>
              </div>
              <div className="flex flex-wrap gap-2">
                {saved && (
                  <p className="self-center text-sm text-success" role="status">
                    {t("onboardingSaved")}
                  </p>
                )}
                {step < 7 && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void saveStep(
                      step,
                      state.current_step === 7 ? 7 : step,
                    )}
                    className={`${buttonClass} border bg-background`}
                  >
                    {busy ? t("saving") : t("save")}
                  </button>
                )}
                {step < 7 ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void saveAndAdvance()}
                    className={`${buttonClass} bg-primary text-primary-foreground`}
                  >
                    {busy ? t("saving") : t("continue")}
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void finish()}
                    className={`${buttonClass} bg-primary text-primary-foreground`}
                  >
                    {busy ? t("saving") : t("goToDashboard")}
                  </button>
                )}
              </div>
            </footer>
          </>
        )}
      </div>
    </main>
  );
}
