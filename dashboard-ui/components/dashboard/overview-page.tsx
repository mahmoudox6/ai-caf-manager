"use client";

import { useDashboardData } from "./data-context";
import { OwnerDashboardWelcome } from "./owner-dashboard-welcome";
import { StatsCards } from "./stats-cards";
import { LeadsChart } from "./leads-chart";
import { OverviewPanels } from "./overview-panels";
import { BlurFade } from "@/components/magicui/blur-fade";
import type { useSourceReadiness } from "@/hooks/use-source-readiness";
import { useI18n } from "@/lib/i18n";

export function OverviewPage({ sourceStatus }: { sourceStatus: ReturnType<typeof useSourceReadiness> }) {
  const { t } = useI18n();
  const {
    date, locationId, summary, finance, sales, currency, alerts,
    alertsLoading, alertsError, activeAlertCount, sectionLoading,
  } = useDashboardData();
  const { readiness, error: readinessError, loading: readinessLoading } = sourceStatus;

  return (
          <BlurFade id="overview" className="space-y-6">
            <OwnerDashboardWelcome
              readiness={readiness}
              profileLoading={sectionLoading.locations}
              readinessLoading={readinessLoading}
            >
              <StatsCards
                summary={summary}
                finance={finance}
                currency={currency}
                activeAlertCount={
                  alertsLoading || alertsError ? null : activeAlertCount
                }
                trafficAvailable={readiness?.traffic_data ?? false}
                occupancyAvailable={readiness?.occupancy_data ?? false}
                revenueAvailable={readiness?.pos ?? false}
              />
              <div className="grid gap-4 xl:grid-cols-[minmax(0,1.8fr)_minmax(300px,1fr)]">
                <div className="min-w-0">
                  {readiness?.traffic_data ? (
                    <LeadsChart
                      data={summary?.hourly ?? []}
                      date={date}
                      loading={sectionLoading.summary}
                    />
                  ) : (
                    <p className="rounded-xl border border-dashed bg-card p-5 text-sm text-muted-foreground">
                      {readinessError
                        ?? (readinessLoading ? t("loading") : t("dashboardNoCameraData"))}
                    </p>
                  )}
                </div>
                <OverviewPanels
                  locationId={locationId}
                  alerts={alerts}
                  alertsLoading={alertsLoading}
                  alertsError={alertsError}
                  sales={sales}
                  salesLoading={sectionLoading.sales}
                  aiSalesAvailable={readiness?.ai_sales_data ?? false}
                  currency={currency}
                />
              </div>
            </OwnerDashboardWelcome>
          </BlurFade>
  );
}
