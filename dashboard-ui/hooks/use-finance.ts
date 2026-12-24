"use client";

import { useCallback, useState } from "react";
import { responseError } from "@/lib/api-client";
import type {
  FinanceReport,
  OperationsReport,
  PosImportPayload,
} from "./use-cafe-dashboard";

export function useFinance(locationId: string, date: string) {
  const [finance, setFinance] = useState<FinanceReport | null>(null);
  const [operations, setOperations] = useState<OperationsReport | null>(null);

  const refreshFinance = useCallback(async (signal?: AbortSignal) => {
    const response = await fetch(
      `/api/finance?date=${encodeURIComponent(date)}&location_id=${encodeURIComponent(locationId)}`,
      { signal },
    );
    if (!response.ok) {
      throw await responseError(response, "Could not load the financial report.");
    }
    const payload = (await response.json()) as FinanceReport;
    if (!signal?.aborted) setFinance(payload);
  }, [date, locationId]);

  const refreshOperations = useCallback(async (signal?: AbortSignal) => {
    const response = await fetch(
      `/api/operations?date=${encodeURIComponent(date)}&location_id=${encodeURIComponent(locationId)}`,
      { signal },
    );
    if (!response.ok) {
      throw await responseError(response, "Could not load the operations report.");
    }
    const payload = (await response.json()) as OperationsReport;
    if (!signal?.aborted) setOperations(payload);
  }, [date, locationId]);

  const reconcileCash = useCallback(async (
    openingCashCents: number,
    countedCashCents: number,
    note: string,
  ) => {
    const response = await fetch("/api/cash-reconciliation", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        business_date: date,
        opening_cash_cents: openingCashCents,
        counted_cash_cents: countedCashCents,
        note,
        location_id: locationId,
      }),
    });
    if (!response.ok) {
      throw await responseError(response, "Could not reconcile the cash drawer.");
    }
  }, [date, locationId]);

  const importPosData = useCallback(async (payload: PosImportPayload) => {
    const response = await fetch("/api/pos/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, location_id: locationId }),
    });
    if (!response.ok) {
      throw await responseError(response, "Could not import POS data.");
    }
  }, [locationId]);

  return {
    finance,
    operations,
    refreshFinance,
    refreshOperations,
    reconcileCash,
    importPosData,
  };
}
