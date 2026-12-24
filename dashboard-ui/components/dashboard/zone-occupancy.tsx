"use client";

import type { ZoneOccupancy as ZoneOccupancyData } from "@/hooks/use-cafe-dashboard";
import { useI18n } from "@/lib/i18n";
import { formatNumber, formatTime } from "@/lib/format";

interface ZoneOccupancyProps {
  zones: ZoneOccupancyData[];
  loading: boolean;
}

function isStale(updatedAt: string): boolean {
  const timestamp = new Date(updatedAt).getTime();
  return !Number.isFinite(timestamp) || Date.now() - timestamp > 60_000;
}

export function ZoneOccupancy({ zones, loading }: ZoneOccupancyProps) {
  const { locale, t } = useI18n();
  return (
    <section id="zones" className="rounded-xl border bg-card p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-semibold">{t("seatingZones")}</h2>
          <p className="text-sm text-muted-foreground">
            {t("seatingDescription")}
          </p>
        </div>
        <span className="text-xs text-muted-foreground">
          {t("calibrationWarning")}
        </span>
      </div>
      {zones.length ? (
        <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {zones.map((zone) => {
            const stale = isStale(zone.updated_at);
            return (
              <li
                key={`${zone.camera_id}-${zone.zone_id}`}
                className="rounded-lg border p-4"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-medium">{zone.name}</p>
                    <p className="text-xs text-muted-foreground">{zone.camera_id}</p>
                  </div>
                  <span
                    className={
                      stale
                        ? "rounded-full bg-warning/10 px-2 py-1 text-xs text-warning"
                        : "rounded-full bg-success/10 px-2 py-1 text-xs text-success"
                    }
                  >
                    {stale ? t("stale") : t("live")}
                  </span>
                </div>
                <p className="mt-3 text-3xl font-semibold tabular-nums">
                  {formatNumber(zone.occupancy, locale)}
                </p>
                <p className="text-xs text-muted-foreground">
                  {t("lastUpdate")} {formatTime(zone.updated_at, locale)}
                </p>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="mt-4 rounded-md border border-dashed p-4 text-sm text-muted-foreground">
          {loading
            ? t("loadingZones")
            : t("noZones")}
        </p>
      )}
    </section>
  );
}
