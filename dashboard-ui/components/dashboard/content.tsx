"use client";

import { OverviewPage } from "./overview-page";
import { TrafficPage } from "./traffic-page";

import { useEffect, useRef } from "react";
import dynamic from "next/dynamic";
import { WelcomeSection } from "./header";
import { ReportsPage } from "./reports-page";

const FinanceOverview = dynamic(() =>
  import("./finance-overview").then((mod) => mod.FinanceOverview),
);
const ZoneOccupancy = dynamic(() =>
  import("./zone-occupancy").then((mod) => mod.ZoneOccupancy),
);
const OwnerOverview = dynamic(() =>
  import("./owner-overview").then((mod) => mod.OwnerOverview),
);
const CafeAssistant = dynamic(() =>
  import("./cafe-assistant").then((mod) => mod.CafeAssistant),
);
const SalesOverview = dynamic(() =>
  import("./sales-overview").then((mod) => mod.SalesOverview),
);
const AiSalesMonitor = dynamic(() =>
  import("./ai-sales-monitor").then((mod) => mod.AiSalesMonitor),
);
const CameraCalibration = dynamic(() =>
  import("./camera-calibration").then((mod) => mod.CameraCalibration),
);
const CameraManagement = dynamic(() =>
  import("./camera-management").then((mod) => mod.CameraManagement),
);
const AlertsPage = dynamic(() =>
  import("./alerts-page").then((mod) => mod.AlertsPage),
);
const AiUsageBilling = dynamic(() =>
  import("./ai-usage-billing").then((mod) => mod.AiUsageBilling),
);
const SettingsPage = dynamic(() =>
  import("./settings-page").then((mod) => mod.SettingsPage),
);
const AdminDashboard = dynamic(() =>
  import("./admin-dashboard").then((mod) => mod.AdminDashboard),
);
import { useDashboardNavigation } from "@/components/dashboard/navigation-context";
import { useDashboardData } from "@/components/dashboard/data-context";
import { useI18n } from "@/lib/i18n";
import { formatDateTime } from "@/lib/format";
import type { DashboardSection } from "@/hooks/use-cafe-dashboard";
import { useSourceReadiness } from "@/hooks/use-source-readiness";

function SectionStatus({
  sections,
  labels,
  loading,
  errors,
  updatedAt,
  locale,
  t,
}: {
  sections: DashboardSection[];
  labels: Partial<Record<DashboardSection, string>>;
  loading: Record<DashboardSection, boolean>;
  errors: Record<DashboardSection, string | null>;
  updatedAt: Record<DashboardSection, string | null>;
  locale: string;
  t: (key: "lastUpdate" | "loading") => string;
}) {
  if (sections.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {sections.map((section) => {
        const error = errors[section];
        const update = updatedAt[section];
        return (
          <span key={section} className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className={`size-1.5 rounded-full ${
                error
                  ? "bg-destructive"
                  : loading[section]
                    ? "bg-warning"
                    : "bg-success"
              }`}
            />
            <span>
              {labels[section]}:{" "}
              {loading[section]
                ? t("loading")
                : error
                  ? update
                    ? `${error} · ${t("lastUpdate")} ${formatDateTime(update, locale)}`
                    : error
                  : update
                    ? `${t("lastUpdate")} ${formatDateTime(update, locale)}`
                    : "—"}
            </span>
          </span>
        );
      })}
    </div>
  );
}

export function DashboardContent() {
  const { locale, t } = useI18n();
  const { activePage } = useDashboardNavigation();
  const mainRef = useRef<HTMLElement>(null);
  const {
    date,
    locationId,
    summary,
    events,
    finance,
    operations,
    sales,
    zones,
    alerts,
    alertsLoading,
    alertsError,
    activeAlertCount,
    cafeName,
    currency,
    sectionLoading,
    sectionErrors,
    sectionUpdatedAt,
    reconcile,
    reconcileCash,
    importPosData,
    createSaleProduct,
    recordCameraSale,
    filterSales,
  } = useDashboardData();
  const { readiness, error: readinessError, loading: readinessLoading } =
    useSourceReadiness(locationId);
  const pageTitle = {
    overview: cafeName || t("cafeOverview"),
    traffic: t("customerTraffic"),
    events: t("customerTraffic"),
    zones: t("seatingZones"),
    finance: t("financeOperations"),
    sales: t("sales"),
    "ai-sales": t("aiSalesMonitor"),
    "ai-usage": t("aiUsageBilling"),
    alerts: t("alerts"),
    cameras: t("cameraManagement"),
    calibration: t("cameraCalibration"),
    owner: t("locations"),
    assistant: t("aiAssistant"),
    reports: t("dailyReport"),
    settings: t("settings"),
    admin: t("adminDashboard"),
  }[activePage];
  const isAssistantPage = activePage === "assistant";
  const statusSections: DashboardSection[] =
    activePage === "overview" || activePage === "reports"
      ? ["summary", "finance", "sales", "locations"]
      : activePage === "traffic" || activePage === "events"
      ? ["summary", "events", "locations"]
        : activePage === "zones"
          ? ["zones", "locations"]
          : activePage === "finance"
            ? ["finance", "operations", "locations"]
            : activePage === "sales"
              ? ["sales", "locations"]
              : [];
  const statusLabels: Partial<Record<DashboardSection, string>> = {
    summary: t("cafeOverview"),
    events: t("entryLog"),
    finance: t("netSales"),
    operations: t("financeOperations"),
    sales: t("sales"),
    zones: t("seatingZones"),
    locations: t("location"),
  };

  useEffect(() => {
    const frame = window.requestAnimationFrame(() => {
      if (mainRef.current) mainRef.current.scrollTop = 0;
    });
    return () => window.cancelAnimationFrame(frame);
  }, [activePage]);

  return (
    <main
      ref={mainRef}
      className={`no-scrollbar w-full flex-1 bg-background px-4 pb-8 pt-5 sm:px-7 sm:pb-10 sm:pt-7 ${
        isAssistantPage ? "overflow-hidden" : "overflow-auto"
      }`}
    >
      <div
        className={`mx-auto flex w-full flex-col ${
          isAssistantPage
            ? "h-full min-h-0 max-w-none gap-4"
            : "max-w-[1440px] gap-6"
        }`}
      >
        <WelcomeSection
          title={pageTitle}
          subtitle={activePage === "overview" ? t("overviewSubtitle") : undefined}
          centered={isAssistantPage}
        />
        <SectionStatus
          sections={statusSections}
          labels={statusLabels}
          loading={sectionLoading}
          errors={sectionErrors}
          updatedAt={sectionUpdatedAt}
          locale={locale}
          t={t}
        />
        {activePage === "overview" && <OverviewPage sourceStatus={{ readiness, error: readinessError, loading: readinessLoading }} />}
        {(activePage === "traffic" || activePage === "events") && <TrafficPage sourceStatus={{ readiness, error: readinessError, loading: readinessLoading }} />}
        {activePage === "zones" && (
          <ZoneOccupancy zones={zones} loading={sectionLoading.zones} />
        )}
        {activePage === "finance" && (
          <FinanceOverview
            finance={finance}
            operations={operations}
            sourceReadiness={readiness}
            sourceReadinessError={readinessError}
            sourceReadinessLoading={readinessLoading}
            loading={
              sectionLoading.finance || sectionLoading.operations
            }
            onImport={importPosData}
            onReconcile={reconcileCash}
          />
        )}
        {activePage === "sales" && (
          <SalesOverview
            sales={sales}
            loading={sectionLoading.sales}
            onCreateProduct={createSaleProduct}
            onRecordSale={recordCameraSale}
            onFilter={filterSales}
          />
        )}
        {activePage === "ai-sales" && <AiSalesMonitor />}
        {activePage === "ai-usage" && <AiUsageBilling />}
        {activePage === "alerts" && <AlertsPage />}
        {activePage === "cameras" && <CameraManagement />}
        {activePage === "calibration" && <CameraCalibration />}
        {activePage === "owner" && (
          <OwnerOverview date={date} />
        )}
        {activePage === "assistant" && (
          <CafeAssistant date={date} locationId={locationId} />
        )}
        {activePage === "reports" && <ReportsPage sourceStatus={{ readiness, error: readinessError, loading: readinessLoading }} />}
        {activePage === "settings" && <SettingsPage />}
        {activePage === "admin" && <AdminDashboard />}
      </div>
    </main>
  );
}


