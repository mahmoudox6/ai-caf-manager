"use client";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { ThemeToggle } from "@/components/theme-toggle";
import { HugeiconsIcon } from "@hugeicons/react";
import { Refresh01Icon } from "@hugeicons/core-free-icons";
import { useI18n } from "@/lib/i18n";
import { useDashboardData } from "@/components/dashboard/data-context";
import { useDashboardNavigation } from "@/components/dashboard/navigation-context";

export function DashboardHeader() {
  const { locale, setLocale, t } = useI18n();
  const { activePage } = useDashboardNavigation();
  const {
    date,
    setDate,
    locationId,
    setLocationId,
    locations,
    refreshing,
    refresh,
  } = useDashboardData();
  const locationPages = new Set([
    "overview",
    "traffic",
    "events",
    "zones",
    "finance",
    "sales",
    "ai-sales",
    "ai-usage",
    "alerts",
    "cameras",
    "calibration",
    "assistant",
    "reports",
  ]);
  const datePages = new Set([
    "overview",
    "traffic",
    "events",
    "finance",
    "sales",
    "ai-sales",
    "alerts",
    "reports",
    "assistant",
  ]);
  const refreshPages = new Set([
    "overview",
    "traffic",
    "events",
    "zones",
    "finance",
    "sales",
    "alerts",
    "reports",
  ]);

  return (
    <header className="sticky top-0 z-10 flex min-h-16 w-full flex-col items-stretch gap-3 border-b bg-background/95 px-4 py-3 backdrop-blur supports-[backdrop-filter]:bg-background/85 sm:px-7 xl:flex-row xl:items-center xl:justify-between xl:gap-4">
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3 xl:flex-1">
        <SidebarTrigger className="-ms-2 mb-0 shrink-0 self-end" />
        {locationPages.has(activePage) && (
            <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">
              {t("location")}
              <select
                value={locationId}
                onChange={(event) => setLocationId(event.target.value)}
                className="h-9 w-40 min-w-36 max-w-52 rounded-md border bg-background px-3 text-sm text-foreground outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring"
                aria-label={t("location")}
              >
                {locations.map((location) => (
                  <option key={location.location_id} value={location.location_id}>
                    {location.name}
                  </option>
                ))}
              </select>
            </label>
        )}
        {datePages.has(activePage) && (
            <label className="grid gap-1.5 text-xs font-medium text-muted-foreground">
              {t("reportDate")}
              <Input
                aria-label={t("reportDate")}
                type="date"
                value={date}
                onChange={(event) => setDate(event.target.value)}
                className="h-9 w-40 rounded-md bg-background"
              />
            </label>
        )}
        {refreshPages.has(activePage) && (
            <Button
              variant="outline"
              size="icon"
              className="mb-0 size-9 shrink-0 self-end rounded-md bg-background"
              onClick={() => void refresh()}
              disabled={refreshing}
              aria-label={refreshing ? t("refreshing") : t("refresh")}
              title={refreshing ? t("refreshing") : t("refresh")}
            >
              <HugeiconsIcon
                icon={Refresh01Icon}
                className={refreshing ? "size-4 motion-safe:animate-spin" : "size-4"}
              />
            </Button>
        )}
      </div>

      <div className="flex items-center gap-3 xl:gap-2">
        <label className="sr-only" htmlFor="language-select">
          {t("language")}
        </label>
        <select
          id="language-select"
          value={locale}
          onChange={(event) => setLocale(event.target.value as "ar" | "fr")}
          className="h-9 max-w-28 rounded-md border bg-background px-2 text-sm"
        >
          <option value="ar">{t("arabic")}</option>
          <option value="fr">{t("french")}</option>
        </select>
        <button
          type="button"
          onClick={async () => {
            try {
              const response = await fetch("/api/auth/logout", { method: "POST" });
              if (response.ok) {
                window.location.reload();
              }
            } catch {
              // Keep current view if logout request fails.
            }
          }}
          className="h-9 rounded-md border px-3 text-sm font-medium transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {t("signOut")}
        </button>
        <ThemeToggle />
      </div>
    </header>
  );
}

interface WelcomeSectionProps {
  title: string;
  subtitle?: string;
  centered?: boolean;
}

export function WelcomeSection({
  title,
  subtitle,
  centered = false,
}: WelcomeSectionProps) {
  return (
    <div className={`pb-1 ${centered ? "text-center" : ""}`}>
      <div>
        <h1
          className={`font-medium leading-[1.35] ${
            centered
              ? "text-[30px] sm:text-[34px]"
              : "text-[28px] sm:text-3xl"
          }`}
        >
          {title}
        </h1>
        {subtitle && (
          <p
            className={`mt-1.5 text-sm text-muted-foreground ${
              centered ? "mx-auto max-w-2xl" : "max-w-2xl"
            }`}
          >
            {subtitle}
          </p>
        )}
      </div>
    </div>
  );
}
