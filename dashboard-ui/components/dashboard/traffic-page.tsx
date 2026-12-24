"use client";

import { useDashboardData } from "./data-context";
import { LeadsChart } from "./leads-chart";
import { LeadsTable } from "./leads-table";
import { TopPerformers } from "./top-performers";
import { BlurFade } from "@/components/magicui/blur-fade";
import type { useSourceReadiness } from "@/hooks/use-source-readiness";
import { useI18n } from "@/lib/i18n";

export function TrafficPage({ sourceStatus }: { sourceStatus: ReturnType<typeof useSourceReadiness> }) {
  const { t } = useI18n();
  const { date, summary, events, sectionLoading, reconcile } = useDashboardData();
  const { readiness, error: readinessError, loading: readinessLoading } = sourceStatus;

  return (
          <BlurFade id="traffic" className="space-y-5">
            <div className="grid gap-5 xl:grid-cols-[minmax(0,1.8fr)_minmax(300px,1fr)]">
              {readiness?.traffic_data ? (
                <LeadsChart
                  data={summary?.hourly ?? []}
                  date={date}
                  loading={sectionLoading.summary}
                />
              ) : (
                <p
                  className="rounded-xl border border-dashed bg-card p-5 text-sm text-muted-foreground"
                  role={readinessError ? "alert" : undefined}
                >
                  {readinessError
                    ?? (readinessLoading ? t("loading") : t("dashboardNoCameraData"))}
                </p>
              )}
              {readiness?.occupancy_data ? (
                <TopPerformers
                  hours={summary?.hourly ?? []}
                  occupancy={summary?.live_occupancy ?? 0}
                  onReconcile={reconcile}
                />
              ) : (
                <p className="rounded-xl border border-dashed bg-card p-5 text-sm text-muted-foreground">
                  {t("dashboardNoCameraData")}
                </p>
              )}
            </div>
            <LeadsTable events={events} loading={sectionLoading.events} />
          </BlurFade>
  );
}
