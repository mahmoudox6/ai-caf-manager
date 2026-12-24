"use client";

import { ChangeEvent, FormEvent, useRef, useState } from "react";
import type {
  FinanceReport,
  OperationsReport,
  PosImportPayload,
} from "@/hooks/use-cafe-dashboard";
import { useI18n } from "@/lib/i18n";
import { formatNumber } from "@/lib/format";
import type { SourceReadiness } from "@/hooks/use-source-readiness";

interface FinanceOverviewProps {
  finance: FinanceReport | null;
  operations: OperationsReport | null;
  sourceReadiness: SourceReadiness | null;
  sourceReadinessError: string | null;
  sourceReadinessLoading: boolean;
  loading: boolean;
  onImport: (payload: PosImportPayload) => Promise<void>;
  onReconcile: (
    openingCashCents: number,
    countedCashCents: number,
    note: string,
  ) => Promise<void>;
}

function formatAmount(amountCents: number, locale: string): string {
  return formatNumber(amountCents / 100, locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function parseAmount(value: string): number | null {
  if (!/^\d+(?:\.\d{1,2})?$/.test(value)) return null;
  const [whole, fraction = ""] = value.split(".");
  const amount = Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
  return Number.isSafeInteger(amount) ? amount : null;
}

function isPosImportPayload(value: unknown): value is PosImportPayload {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return false;
  }
  const payload = value as Record<string, unknown>;
  return (
    typeof payload.source === "string" &&
    (payload.orders === undefined || Array.isArray(payload.orders)) &&
    (payload.payments === undefined || Array.isArray(payload.payments)) &&
    (payload.refunds === undefined || Array.isArray(payload.refunds))
  );
}

export function FinanceOverview({
  finance,
  operations,
  sourceReadiness,
  sourceReadinessError,
  sourceReadinessLoading,
  loading,
  onImport,
  onReconcile,
}: FinanceOverviewProps) {
  const { t, locale } = useI18n();
  const readiness = sourceReadiness;
  const fileInput = useRef<HTMLInputElement>(null);
  const [openingCash, setOpeningCash] = useState("");
  const [countedCash, setCountedCash] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleImport = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setError(null);
    setMessage(null);
    setBusy(true);
    try {
      const payload: unknown = JSON.parse(await file.text());
      if (!isPosImportPayload(payload)) {
        throw new Error(t("invalidPosFile"));
      }
      await onImport(payload);
      setMessage(t("posImported"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("posImportError"));
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  };

  const handleReconcile = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const opening = parseAmount(openingCash);
    const counted = parseAmount(countedCash);
    if (opening === null || counted === null) {
      setError(t("invalidCashAmount"));
      return;
    }
    if (!note.trim()) {
      setError(t("cashNoteRequired"));
      return;
    }
    setError(null);
    setMessage(null);
    setBusy(true);
    try {
      await onReconcile(opening, counted, note.trim());
      setMessage(t("cashSaved"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : t("cashError"));
    } finally {
      setBusy(false);
    }
  };

  const cards = [
    { label: t("netSales"), value: finance ? formatAmount(finance.net_sales_cents, locale) : "—" },
    { label: t("discounts"), value: finance ? formatAmount(finance.discounts_cents, locale) : "—" },
    { label: t("refunds"), value: finance ? formatAmount(finance.refunds_cents, locale) : "—" },
    {
      label: t("canceledOrders"),
      value:
        finance === null
          ? "—"
          : formatNumber(finance.canceled_orders, locale),
    },
    {
      label: t("averageServiceTime"),
      value:
        operations?.average_service_seconds === null ||
        operations?.average_service_seconds === undefined
          ? "—"
          : `${formatNumber(Math.floor(operations.average_service_seconds / 60), locale)}${t("minutesShort")} ${
              formatNumber(operations.average_service_seconds % 60, locale)
            }${t("secondsShort")}`,
    },
    {
      label: t("tablesWithOrders"),
      value: operations
        ? formatNumber(operations.table_turnover.length, locale)
        : "—",
    },
    {
      label: t("peakOrderHour"),
      value: operations?.peak_order_hour ?? "—",
    },
    {
      label: t("staffWithOrders"),
      value: operations
        ? formatNumber(operations.staff_performance.length, locale)
        : "—",
    },
  ];

  return (
    <section id="finance" className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold">{t("financialIntelligence")}</h2>
        <p className="text-sm text-muted-foreground">
          {t("currencyNotice")}
        </p>
      </div>
      {error && (
        <div
          className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          role="alert"
        >
          {error}
        </div>
      )}
      {sourceReadinessError && (
        <p className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive" role="alert">
          {sourceReadinessError}
        </p>
      )}
      {message && (
        <div className="rounded-md border px-3 py-2 text-sm" role="status">
          {message}
        </div>
      )}
      {readiness?.pos ? (
        <dl className="grid grid-cols-2 gap-x-6 gap-y-5 border-y py-5 sm:grid-cols-4">
          {cards.map((card) => (
            <div key={card.label} className="min-w-0">
              <dt className="text-sm text-muted-foreground">{card.label}</dt>
              <dd className="mt-2 break-words text-xl font-medium tabular-nums sm:text-2xl">
                {loading ? "…" : card.value}
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="rounded-lg border border-dashed bg-muted/20 p-4 text-sm text-muted-foreground">
          {sourceReadinessError
            ?? (sourceReadinessLoading ? t("loading") : t("posNotAvailable"))}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="rounded-xl border bg-card p-4">
          <h3 className="font-medium">{t("cashDrawer")}</h3>
          {finance?.cash_drawer ? (
            <div className="mt-3 space-y-1 text-sm">
              <p>{t("expected")}: {formatAmount(finance.cash_drawer.expected_cash_cents, locale)}</p>
              <p>{t("counted")}: {formatAmount(finance.cash_drawer.counted_cash_cents, locale)}</p>
              <p
                className={
                  finance.cash_drawer.discrepancy_flag
                    ? "font-semibold text-destructive"
                    : "font-semibold text-success"
                }
              >
                {t("difference")}: {formatAmount(finance.cash_drawer.discrepancy_cents, locale)}
              </p>
            </div>
          ) : (
            <p className="mt-2 text-sm text-muted-foreground">
              {loading || sourceReadinessLoading
                ? t("loading")
                : readiness?.pos
                  ? t("noDrawerCount")
                  : t("posNotAvailable")}
            </p>
          )}
          <form onSubmit={handleReconcile} className="mt-4 grid gap-3">
            <label className="grid gap-1 text-sm">
              {t("openingCash")}
              <input
                type="number"
                min="0"
                step="0.01"
                inputMode="decimal"
                value={openingCash}
                onChange={(event) => setOpeningCash(event.target.value)}
                className="h-9 rounded-md border bg-background px-3"
                required
              />
            </label>
            <label className="grid gap-1 text-sm">
              {t("countedCash")}
              <input
                type="number"
                min="0"
                step="0.01"
                inputMode="decimal"
                value={countedCash}
                onChange={(event) => setCountedCash(event.target.value)}
                className="h-9 rounded-md border bg-background px-3"
                required
              />
            </label>
            <label className="grid gap-1 text-sm">
              {t("note")}
              <input
                value={note}
                onChange={(event) => setNote(event.target.value)}
                placeholder={t("cashNotePlaceholder")}
                className="h-9 rounded-md border bg-background px-3"
                required
              />
            </label>
            <button
              type="submit"
              disabled={busy}
              className="h-9 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground disabled:opacity-50"
            >
              {t("saveCashCount")}
            </button>
          </form>
        </div>
        <div className="rounded-xl border bg-card p-4">
          <h3 className="font-medium">{t("importPos")}</h3>
          <p className="mt-2 text-sm text-muted-foreground">
            {t("uploadJson")}
          </p>
          <input
            ref={fileInput}
            type="file"
            accept=".json,application/json"
            onChange={(event) => void handleImport(event)}
            className="mt-4 block w-full text-sm file:me-3 file:rounded-md file:border file:bg-background file:px-3 file:py-2"
            aria-label={t("selectJson")}
            disabled={busy}
          />
          {finance && readiness?.pos && (
            <div className="mt-4">
              <h4 className="text-sm font-medium">{t("paymentMethods")}</h4>
              {finance.payment_breakdown.length ? (
                <ul className="mt-2 space-y-1 text-sm">
                  {finance.payment_breakdown.map((payment) => (
                    <li key={payment.method} className="flex justify-between gap-4">
                      <span className="capitalize">{payment.method}</span>
                      <span className="tabular-nums">
                        {formatAmount(payment.net_cents, locale)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-2 text-sm text-muted-foreground">{t("noPayments")}</p>
              )}
            </div>
          )}
        </div>
      </div>
      {operations?.table_turnover.length ? (
        <div className="rounded-xl border bg-card p-4">
          <h3 className="font-medium">{t("ordersByTable")}</h3>
          <ul className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {operations.table_turnover.map((table) => (
              <li
                key={table.table_id}
                className="flex justify-between rounded-md border px-3 py-2 text-sm"
              >
                <span>{t("table")} {table.table_id}</span>
                <span className="tabular-nums">
                  {formatNumber(table.completed_orders, locale)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {operations?.staff_performance.length ? (
        <div className="rounded-xl border bg-card p-4">
          <h3 className="font-medium">{t("ordersByStaff")}</h3>
          <ul className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {operations.staff_performance.map((staff) => (
              <li
                key={staff.staff_id}
                className="rounded-md border px-3 py-2 text-sm"
              >
                <p className="font-medium">{staff.staff_id}</p>
                <p className="mt-1 text-muted-foreground">
                  {formatNumber(staff.completed_orders, locale)} {t("orders")}
                  {staff.average_service_seconds === null
                    ? ""
                    : ` · ${formatNumber(Math.floor(staff.average_service_seconds / 60), locale)}${t("minutesShort")} ${
                        formatNumber(staff.average_service_seconds % 60, locale)
                      }${t("secondsShort")} ${t("averageShort")}`}
                </p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
