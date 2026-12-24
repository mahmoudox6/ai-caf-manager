"use client";

import { useMemo, useState } from "react";
import type { FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { HourlyCount } from "@/hooks/use-cafe-dashboard";
import { formatNumber } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

interface TopPerformersProps {
  hours: HourlyCount[];
  occupancy: number;
  onReconcile: (occupancy: number) => Promise<void>;
}

export function TopPerformers({
  hours,
  occupancy,
  onReconcile,
}: TopPerformersProps) {
  const { locale, t } = useI18n();
  const [headcount, setHeadcount] = useState("");
  const [validationMessage, setValidationMessage] = useState("");
  const [saving, setSaving] = useState(false);
  const busiestHours = useMemo(
    () =>
      [...hours]
        .filter((hour) => hour.entries > 0)
        .sort(
          (left, right) =>
            right.entries - left.entries ||
            left.hour.localeCompare(right.hour),
        )
        .slice(0, 5),
    [hours],
  );
  const maxEntries = Math.max(1, ...busiestHours.map((hour) => hour.entries));

  async function submitReconciliation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const parsed = Number(headcount);
    if (!Number.isSafeInteger(parsed) || parsed < 0) {
      setValidationMessage(t("invalidOccupancy"));
      return;
    }
    setValidationMessage("");
    setSaving(true);
    try {
      await onReconcile(parsed);
      setHeadcount("");
    } catch {
      setValidationMessage(t("saveOccupancyError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="w-full shrink-0 rounded-xl border bg-card text-card-foreground lg:w-72">
      <div className="border-b border-border/70 p-4">
        <h3 className="text-base font-medium">{t("peakHours")}</h3>
      </div>
      <div className="space-y-5 p-4">
        {busiestHours.length === 0 ? (
          <p className="py-3 text-sm text-muted-foreground">
            {t("noArrivals")}
          </p>
        ) : (
          <ol className="space-y-4">
            {busiestHours.map((hour, index) => (
              <li key={hour.hour}>
                <div className="mb-2 flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-medium tabular-nums text-secondary-foreground">
                      {formatNumber(index + 1, locale)}
                    </span>
                    <span className="truncate text-sm font-medium tabular-nums">
                      {hour.hour}
                    </span>
                  </div>
                  <span className="shrink-0 text-sm tabular-nums">
                    {formatNumber(hour.entries, locale)} {t("entries")}
                  </span>
                </div>
                <div
                  aria-hidden="true"
                  className="h-2 overflow-hidden rounded-full bg-muted"
                >
                  <div
                    className="h-full rounded-full bg-primary transition-[width] duration-300"
                    style={{ width: `${(hour.entries / maxEntries) * 100}%` }}
                  />
                </div>
              </li>
            ))}
          </ol>
        )}

        <form
          onSubmit={submitReconciliation}
          className="border-t border-border/50 pt-4"
        >
          <div className="mb-3 flex items-center justify-between gap-3">
            <label
              htmlFor="occupancy-correction"
              className="inline-flex items-center gap-2 text-sm font-medium"
            >
              <span
                aria-hidden="true"
                className="size-2 rounded-full bg-success"
              />
              {t("liveOccupancy")}
            </label>
            <span className="text-sm tabular-nums text-muted-foreground">
              {formatNumber(occupancy, locale)}
            </span>
          </div>
          <div className="flex gap-2">
            <Input
              id="occupancy-correction"
              type="number"
              min="0"
              step="1"
              value={headcount}
              onChange={(event) => setHeadcount(event.target.value)}
              placeholder={t("correctHeadcount")}
              aria-label={t("correctHeadcount")}
              className="h-9 min-w-0"
            />
            <Button type="submit" className="h-9" disabled={saving}>
              {saving ? t("saving") : t("set")}
            </Button>
          </div>
          {validationMessage && (
            <p className="mt-2 text-sm text-destructive" role="alert">
              {validationMessage}
            </p>
          )}
        </form>
      </div>
    </section>
  );
}
