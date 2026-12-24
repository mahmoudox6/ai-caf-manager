"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  CafeSummary,
  FinanceReport,
} from "@/hooks/use-cafe-dashboard";
import { formatCurrency, formatNumber } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

interface StatsCardsProps {
  summary: CafeSummary | null;
  finance: FinanceReport | null;
  currency: string;
  activeAlertCount: number | null;
  trafficAvailable: boolean;
  occupancyAvailable: boolean;
  revenueAvailable: boolean;
}

export function StatsCards({
  summary,
  finance,
  currency,
  activeAlertCount,
  trafficAvailable,
  occupancyAvailable,
  revenueAvailable,
}: StatsCardsProps) {
  const { locale, t } = useI18n();
  const stats = [
    {
      title: t("revenue"),
      value: revenueAvailable && finance
        ? formatCurrency(finance.net_sales_cents / 100, currency, locale)
        : null,
      detail: t("selectedDay"),
    },
    {
      title: t("peopleEntered"),
      value: trafficAvailable && summary
        ? formatNumber(summary.entries, locale)
        : null,
      detail: t("selectedDay"),
    },
    {
      title: t("insideNow"),
      value: occupancyAvailable && summary
        ? formatNumber(summary.live_occupancy, locale)
        : null,
      detail: t("liveOccupancy"),
    },
    {
      title: t("activeAlerts"),
      value: activeAlertCount === null
        ? null
        : formatNumber(activeAlertCount, locale),
      detail: t("currentStatus"),
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {stats.map((stat) => (
        <Card key={stat.title} className="min-w-0 border-border/80 shadow-none">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground">
              {stat.title}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <p className="truncate text-2xl font-medium leading-tight tabular-nums sm:text-3xl">
              {stat.value ?? "—"}
            </p>
            <p className="mt-2 text-xs text-muted-foreground">{stat.detail}</p>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
