"use client";

import { type ReactNode } from "react";
import Link from "next/link";
import { useI18n } from "@/lib/i18n";
import type { SourceReadiness } from "@/hooks/use-source-readiness";
import { useDashboardData } from "@/components/dashboard/data-context";
import { dashboardPathForPage } from "@/components/dashboard/navigation-routes";
import type { DashboardPage } from "@/components/dashboard/navigation-context";

export function OwnerDashboardWelcome({
  readiness,
  profileLoading,
  readinessLoading,
  children,
}: {
  readiness: SourceReadiness | null;
  profileLoading: boolean;
  readinessLoading: boolean;
  children: ReactNode;
}) {
  const { t } = useI18n();
  const { ownerName, cafeName, integrations } = useDashboardData();

  const checks: Array<[keyof SourceReadiness, string, DashboardPage | ""]> = [
    ["entrance_camera", t("entranceCamera"), "calibration"],
    ["seating_zones", t("seatingZones"), "calibration"],
    ["pos", t("importPos"), "finance"],
    ["product_catalog", t("importCatalog"), "ai-sales"],
    ["ai_assistant", t("aiAssistant"), "assistant"],
    ["automatic_alerts", t("alerts"), "alerts"],
    ["ai_accuracy_dashboard", t("aiAccuracyTitle"), ""],
  ] as const;
  const pending = checks.filter(
    ([key]) => !readiness?.[key]
      && integrations[key] !== "unavailable",
  );
  return (
    <section className="space-y-4">
      <div className="rounded-xl border bg-card px-5 py-3">
        <p className="text-sm text-muted-foreground">{t("dashboardWelcome")}</p>
        <h2 className="mt-1 text-2xl font-semibold">
          {ownerName
            ? t("dashboardGreeting").replace("{name}", ownerName)
            : cafeName}
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {t("dashboardCafeName").replace("{name}", cafeName)}
        </p>
      </div>

      {!profileLoading && !readinessLoading && readiness && pending.length > 0 && (
        <details className="rounded-xl border bg-card px-4 py-3">
          <summary className="cursor-pointer text-sm font-semibold">
            {t("onboardingOptionalChecklist")} · {pending.length}
          </summary>
          <p className="mt-2 text-sm text-muted-foreground">
            {t("onboardingOptionalChecklistDescription")}
          </p>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => {
                window.sessionStorage.setItem("cafe-onboarding-resume", "1");
                window.location.reload();
              }}
              className="h-9 rounded-md border px-3 text-sm font-medium"
            >
              {t("continueSetup")}
            </button>
          </div>
          <ul className="mt-4 grid gap-2 sm:grid-cols-2">
            {pending.map(([key, label, page]) => (
              <li key={key} className="flex items-center justify-between gap-3 rounded-lg border p-3 text-sm">
                <span>{label}</span>
                {page ? (
                  <Link className="shrink-0 font-medium text-primary hover:underline" href={dashboardPathForPage(page)}>
                    {t("configure")}
                  </Link>
                ) : (
                  <span className="shrink-0 text-xs text-muted-foreground">{t("unavailable")}</span>
                )}
              </li>
            ))}
          </ul>
        </details>
      )}

      {!readinessLoading
        && !readiness?.occupancy_data
        && !readiness?.pos
        && !readiness?.ai_sales_data ? (
        <div className="rounded-xl border border-dashed bg-card p-6">
          <h3 className="font-semibold">{t("dashboardNoDataTitle")}</h3>
          <p className="mt-1 max-w-2xl text-sm leading-6 text-muted-foreground">
            {t("dashboardNoDataDescription")}
          </p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href="/dashboard/cameras/calibration" className="rounded-md border px-3 py-2 text-sm font-medium">
              {t("openCalibration")}
            </Link>
            <Link href="/dashboard/finance" className="rounded-md border px-3 py-2 text-sm font-medium">
              {t("importPos")}
            </Link>
          </div>
        </div>
      ) : null}
      {children}
    </section>
  );
}
