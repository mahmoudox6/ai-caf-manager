"use client";

import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  DropdownMenuSeparator,
  DropdownMenuCheckboxItem,
  DropdownMenuGroup,
} from "@/components/ui/dropdown-menu";
import { HugeiconsIcon } from "@hugeicons/react";
import {
  Settings01Icon,
} from "@hugeicons/core-free-icons";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useReducedMotion } from "motion/react";
import type { HourlyCount } from "@/hooks/use-cafe-dashboard";
import { useI18n } from "@/lib/i18n";
import { formatNumber } from "@/lib/format";

type ChartType = "line" | "area";

interface LeadsChartProps {
  data: HourlyCount[];
  date: string;
  loading: boolean;
}

interface CustomTooltipProps {
  active?: boolean;
  payload?: Array<{
    value: number;
    dataKey: string;
    color: string;
  }>;
  label?: string;
}

const series = {
  entries: { color: "var(--chart-1)" },
  exits: { color: "var(--chart-2)" },
};

function CustomTooltip({ active, payload, label }: CustomTooltipProps) {
  const { locale, t } = useI18n();
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-card border rounded-md p-3 shadow-lg">
      <p className="mb-2 text-sm text-muted-foreground">{label}</p>
      <div className="grid gap-y-1">
        {payload.map((entry) => (
          <div key={entry.dataKey} className="flex items-center gap-1.5">
            <span
              className="size-2 rounded-full"
              style={{ backgroundColor: entry.color }}
            />
            <span className="text-sm font-medium">
              {entry.dataKey === "entries" ? t("entries") : t("exits")}:{" "}
              {formatNumber(entry.value, locale)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function LeadsChart({ data, date, loading }: LeadsChartProps) {
  const { t } = useI18n();
  const chartId = useId();
  const prefersReducedMotion = useReducedMotion();
  const [chartType, setChartType] = useState<ChartType>("line");
  const [showGrid, setShowGrid] = useState(true);
  const [visibleLines, setVisibleLines] = useState({
    entries: true,
    exits: true,
  });
  const axisColor = "var(--muted-foreground)";
  const gridColor = "var(--border)";

  const toggleLine = (line: keyof typeof visibleLines) => {
    setVisibleLines((previous) => ({
      ...previous,
      [line]: !previous[line],
    }));
  };

  const chartProps = {
    data,
    margin: { top: 10, right: 4, left: 4, bottom: 0 },
  };
  const chartGrid = showGrid ? (
    <CartesianGrid
      strokeDasharray="3 3"
      stroke={gridColor}
      vertical={false}
    />
  ) : null;
  const axes = (
    <>
      <XAxis
        dataKey="hour"
        axisLine={false}
        tickLine={false}
        tick={{ fontSize: 12, fill: axisColor }}
      />
      <YAxis
        allowDecimals={false}
        axisLine={false}
        tickLine={false}
        tick={{ fontSize: 12, fill: axisColor }}
      />
      <Tooltip content={<CustomTooltip />} />
    </>
  );

  return (
    <section className="min-w-0 flex-1 rounded-xl border bg-card text-card-foreground">
      <div className="flex flex-col gap-3 border-b border-border/70 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-5">
        <div>
          <h3 className="text-base font-medium">{t("peopleByHour")}</h3>
          <p className="mt-1 text-sm text-muted-foreground">
            {loading ? `${t("customerTraffic")}…` : date}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="me-2 hidden items-center gap-3 text-sm md:flex">
            {Object.entries(series).map(([key, item]) => (
              <span key={key} className="flex items-center gap-1.5">
                <span
                  className="size-2 rounded-full"
                  style={{ backgroundColor: item.color }}
                />
                {key === "entries" ? t("entries") : t("exits")}
              </span>
            ))}
          </div>
          <DropdownMenu>
            <DropdownMenuTrigger
              render={
                <Button variant="outline" size="icon" className="size-9 rounded-md" aria-label={t("chartOptions")}>
                  <HugeiconsIcon icon={Settings01Icon} className="size-4" />
                </Button>
              }
            />
            <DropdownMenuContent align="end" className="w-48">
              <DropdownMenuGroup>
                <DropdownMenuItem onClick={() => setChartType("line")}>
                  {t("lineChart")} {chartType === "line" && "✓"}
                </DropdownMenuItem>
                <DropdownMenuItem onClick={() => setChartType("area")}>
                  {t("areaChart")} {chartType === "area" && "✓"}
                </DropdownMenuItem>
              </DropdownMenuGroup>
              <DropdownMenuSeparator />
              <DropdownMenuCheckboxItem
                checked={showGrid}
                onCheckedChange={setShowGrid}
              >
                {t("showGrid")}
              </DropdownMenuCheckboxItem>
              <DropdownMenuSeparator />
              {Object.entries(visibleLines).map(([key, visible]) => (
                <DropdownMenuCheckboxItem
                  key={key}
                  checked={visible}
                  onCheckedChange={() =>
                    toggleLine(key as keyof typeof visibleLines)
                  }
                >
                  {key === "entries" ? t("entries") : t("exits")}
                </DropdownMenuCheckboxItem>
              ))}
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onClick={() => {
                  setChartType("line");
                  setShowGrid(true);
                  setVisibleLines({ entries: true, exits: true });
                }}
              >
                {t("resetChart")}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
      <div className="p-4 sm:p-5">
        {data.length === 0 && !loading ? (
          <div className="grid h-[200px] place-items-center px-4 text-center text-sm text-muted-foreground sm:h-[250px]">
            {t("noTrafficData")}
          </div>
        ) : (
          <div className="h-[200px] w-full sm:h-[250px]">
            <ResponsiveContainer width="100%" height="100%">
              {chartType === "area" ? (
                <AreaChart {...chartProps}>
                  {chartGrid}
                  {axes}
                  <defs>
                    {Object.entries(series).map(([key, item]) => (
                      <linearGradient
                        key={key}
                        id={`gradient-${chartId}-${key}`}
                        x1="0"
                        y1="0"
                        x2="0"
                        y2="1"
                      >
                        <stop offset="0%" stopColor={item.color} stopOpacity={0.3} />
                        <stop offset="100%" stopColor={item.color} stopOpacity={0} />
                      </linearGradient>
                    ))}
                  </defs>
                  {visibleLines.entries && (
                    <Area
                      type="monotone"
                      dataKey="entries"
                      stroke={series.entries.color}
                      strokeWidth={2}
                      fill={`url(#gradient-${chartId}-entries)`}
                      dot={false}
                      isAnimationActive={!prefersReducedMotion}
                      animationDuration={420}
                    />
                  )}
                  {visibleLines.exits && (
                    <Area
                      type="monotone"
                      dataKey="exits"
                      stroke={series.exits.color}
                      strokeWidth={2}
                      fill={`url(#gradient-${chartId}-exits)`}
                      dot={false}
                      isAnimationActive={!prefersReducedMotion}
                      animationDuration={420}
                    />
                  )}
                </AreaChart>
              ) : (
                <LineChart {...chartProps}>
                  {chartGrid}
                  {axes}
                  {visibleLines.entries && (
                    <Line
                      type="monotone"
                      dataKey="entries"
                      stroke={series.entries.color}
                      strokeWidth={2}
                      dot={false}
                      activeDot={{ r: 4, strokeWidth: 0 }}
                      isAnimationActive={!prefersReducedMotion}
                      animationDuration={420}
                    />
                  )}
                  {visibleLines.exits && (
                    <Line
                      type="monotone"
                      dataKey="exits"
                      stroke={series.exits.color}
                      strokeWidth={2}
                      dot={false}
                      activeDot={{ r: 4, strokeWidth: 0 }}
                      isAnimationActive={!prefersReducedMotion}
                      animationDuration={420}
                    />
                  )}
                </LineChart>
              )}
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </section>
  );
}
