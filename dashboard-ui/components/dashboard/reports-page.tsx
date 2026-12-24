"use client";

import Link from "next/link";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useDashboardData } from "./data-context";
import type { useSourceReadiness } from "@/hooks/use-source-readiness";
import { useI18n } from "@/lib/i18n";
import { formatCurrency, formatNumber } from "@/lib/format";
import { LeadsChart } from "./leads-chart";

export function ReportsPage({ sourceStatus }: { sourceStatus: ReturnType<typeof useSourceReadiness> }) {
  const { t, locale } = useI18n();
  const { date, summary, finance, sales, currency, sectionLoading, sectionErrors } = useDashboardData();
  const { readiness, loading, error } = sourceStatus;

  if (loading) return <p className="text-sm text-muted-foreground">{t("loading")}</p>;
  if (error) return <p role="alert" className="text-sm text-destructive">{error}</p>;

  const reports = [
    {
      title: t("customerTraffic"), href: "/dashboard/traffic",
      available: readiness?.traffic_data,
      loading: sectionLoading.summary, error: sectionErrors.summary,
      value: summary ? formatNumber(summary.entries, locale) : null,
    },
    {
      title: t("financeOperations"), href: "/dashboard/finance",
      available: readiness?.pos,
      loading: sectionLoading.finance, error: sectionErrors.finance,
      value: finance ? formatCurrency(finance.net_sales_cents / 100, currency, locale) : null,
    },
    {
      title: t("sales"), href: "/dashboard/sales",
      available: readiness?.ai_sales_data,
      loading: sectionLoading.sales, error: sectionErrors.sales,
      value: sales ? formatNumber(sales.total_units, locale) : null,
    },
  ];
  return (
    <div className="space-y-5">
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {reports.map((report) => (
          <Card key={report.href} className="shadow-none">
            <CardHeader><CardTitle>{report.title}</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              {report.error ? <p role="alert" className="text-sm text-destructive">{report.error}</p>
                : report.loading ? <p className="text-sm text-muted-foreground">{t("loading")}</p>
                : report.available && report.value !== null ? <p className="text-2xl tabular-nums">{report.value}</p>
                : <p className="text-sm text-muted-foreground">{t("dashboardNoDataTitle")}</p>}
              <Link href={report.href} className="text-sm font-medium text-primary hover:underline">{t("viewAll")}</Link>
            </CardContent>
          </Card>
        ))}
      </div>
      {readiness?.traffic_data && !sectionErrors.summary && (
        <LeadsChart data={summary?.hourly ?? []} date={date} loading={sectionLoading.summary} />
      )}
    </div>
  );
}
