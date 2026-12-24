"use client";

import { useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { HugeiconsIcon } from "@hugeicons/react";
import { ArrowDown01Icon, Search01Icon } from "@hugeicons/core-free-icons";
import type { CrossingEvent } from "@/hooks/use-cafe-dashboard";
import { useI18n } from "@/lib/i18n";
import { formatDateTime, formatNumber } from "@/lib/format";

interface LeadsTableProps {
  events: CrossingEvent[];
  loading: boolean;
}

export function LeadsTable({ events, loading }: LeadsTableProps) {
  const { locale, t } = useI18n();
  const [query, setQuery] = useState("");
  const [latestFirst, setLatestFirst] = useState(true);
  const filteredEvents = useMemo(() => {
    const search = query.trim().toLowerCase();
    const result = events.filter((event) =>
      [
        event.direction,
        event.camera_id,
        event.track_id === null ? "" : formatNumber(event.track_id, locale),
        formatDateTime(event.event_time, locale),
      ].some((value) => value.toLowerCase().includes(search))
    );
    return result.sort((left, right) =>
      latestFirst
        ? right.id - left.id
        : left.id - right.id
    );
  }, [events, latestFirst, locale, query]);

  return (
    <div
      id="events"
      className="overflow-hidden rounded-xl border bg-card text-card-foreground"
    >
      <div className="flex flex-col gap-3 border-b px-4 py-3.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <h3 className="font-medium text-base">{t("recentCrossings")}</h3>
          <div className="h-5 w-px bg-border hidden sm:block" />
          <span className="text-sm text-muted-foreground">
            {formatNumber(filteredEvents.length, locale)} {t("eventsCount")}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative min-w-0 flex-1 sm:flex-none">
            <HugeiconsIcon
              icon={Search01Icon}
              className="absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              placeholder={t("searchCrossings")}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              className="h-9 w-full border-border bg-background ps-9 text-sm sm:w-52"
              aria-label={t("searchCrossings")}
            />
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-9 shrink-0 gap-2"
            onClick={() => setLatestFirst((current) => !current)}
          >
            <HugeiconsIcon
              icon={ArrowDown01Icon}
              className={`size-4 ${latestFirst ? "" : "rotate-180"}`}
            />
            {latestFirst ? t("latest") : t("earliest")}
          </Button>
        </div>
      </div>
      <div className="divide-y sm:hidden">
        {filteredEvents.length ? (
          filteredEvents.map((event) => (
            <article key={event.id} className="px-4 py-4">
              <div className="flex items-center justify-between gap-3">
                <time
                  className="min-w-0 text-sm tabular-nums text-muted-foreground"
                  dateTime={event.event_time}
                >
                  {formatDateTime(event.event_time, locale)}
                </time>
                <span
                  className={
                    event.direction === "ENTER"
                      ? "shrink-0 rounded-md border border-success/30 bg-success/10 px-2 py-1 text-xs font-medium text-success"
                      : "shrink-0 rounded-md border border-chart-2/30 bg-chart-2/10 px-2 py-1 text-xs font-medium text-chart-2"
                  }
                >
                  {event.direction === "ENTER" ? t("entry") : t("exit")}
                </span>
              </div>
              <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3">
                <div className="min-w-0">
                  <dt className="text-xs text-muted-foreground">
                    {t("anonymousTrack")}
                  </dt>
                  <dd className="mt-1 break-words text-sm tabular-nums">
                    {event.track_id === null
                      ? "—"
                      : formatNumber(event.track_id, locale)}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-xs text-muted-foreground">
                    {t("camera")}
                  </dt>
                  <dd className="mt-1 break-words text-sm">
                    {event.camera_id}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-xs text-muted-foreground">
                    {t("occupancy")}
                  </dt>
                  <dd className="mt-1 text-sm tabular-nums">
                    {formatNumber(event.occupancy, locale)}
                  </dd>
                </div>
              </dl>
            </article>
          ))
        ) : (
          <p className="px-4 py-8 text-center text-sm text-muted-foreground">
            {loading
              ? t("loadingCrossings")
              : query
                ? t("noMatchingCrossings")
                : t("noCrossings")}
          </p>
        )}
      </div>
      <div
        className="hidden overflow-x-auto focus-visible:rounded-sm focus-visible:outline-2 focus-visible:outline-ring sm:block"
        role="region"
        tabIndex={0}
        aria-label={t("recentCrossings")}
      >
        <Table aria-label={t("recentCrossings")}>
          <TableHeader>
            <TableRow>
              <TableHead>{t("time")}</TableHead>
              <TableHead>{t("direction")}</TableHead>
              <TableHead>{t("anonymousTrack")}</TableHead>
              <TableHead>{t("camera")}</TableHead>
              <TableHead className="text-end">{t("occupancy")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredEvents.map((event) => (
              <TableRow key={event.id}>
                <TableCell className="whitespace-nowrap">
                  {formatDateTime(event.event_time, locale)}
                </TableCell>
                <TableCell>
                  <span
                    className={
                      event.direction === "ENTER"
                        ? "inline-flex rounded-md border border-success/30 bg-success/10 px-2 py-1 text-xs font-medium text-success"
                        : "inline-flex rounded-md border border-chart-2/30 bg-chart-2/10 px-2 py-1 text-xs font-medium text-chart-2"
                    }
                  >
                    {event.direction === "ENTER" ? t("entry") : t("exit")}
                  </span>
                </TableCell>
                <TableCell>
                  {event.track_id === null
                    ? "—"
                    : formatNumber(event.track_id, locale)}
                </TableCell>
                <TableCell>{event.camera_id}</TableCell>
                <TableCell className="text-end tabular-nums">
                  {formatNumber(event.occupancy, locale)}
                </TableCell>
              </TableRow>
            ))}
            {!filteredEvents.length && (
              <TableRow>
                <TableCell
                  colSpan={5}
                  className="h-24 text-center text-muted-foreground"
                >
                  {loading
                    ? t("loadingCrossings")
                    : query
                      ? t("noMatchingCrossings")
                      : t("noCrossings")}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
