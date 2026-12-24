"use client";

import { useCallback, useState } from "react";
import { responseError } from "@/lib/api-client";
import type {
  CreateSaleProductPayload,
  RecordCameraSalePayload,
  SalesReport,
} from "./use-cafe-dashboard";

export function useSales(locationId: string, date: string) {
  const [sales, setSales] = useState<SalesReport | null>(null);

  const refreshSales = useCallback(async (signal?: AbortSignal) => {
    const response = await fetch(
      `/api/sales?date=${encodeURIComponent(date)}&location_id=${encodeURIComponent(locationId)}`,
      { signal },
    );
    if (!response.ok) {
      throw await responseError(response, "Could not load the sales report.");
    }
    const payload = (await response.json()) as SalesReport;
    if (!signal?.aborted) setSales(payload);
  }, [date, locationId]);

  const createSaleProduct = useCallback(async (
    payload: CreateSaleProductPayload,
  ) => {
    const response = await fetch("/api/sales/products", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, location_id: locationId }),
    });
    if (!response.ok) {
      throw await responseError(response, "Could not create the product.");
    }
  }, [locationId]);

  const recordCameraSale = useCallback(async (
    payload: RecordCameraSalePayload,
  ) => {
    const response = await fetch("/api/sales/camera", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, location_id: locationId }),
    });
    if (!response.ok) {
      throw await responseError(response, "Could not register the camera sale.");
    }
  }, [locationId]);

  const filterSales = useCallback(async (
    question: string,
    language: "ar" | "fr",
  ) => {
    const response = await fetch("/api/sales/filter", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, language, date, location_id: locationId }),
    });
    if (!response.ok) {
      throw await responseError(response, "Could not filter sales products.");
    }
    const payload = (await response.json()) as { matches: string[] };
    return payload.matches;
  }, [date, locationId]);

  return {
    sales,
    refreshSales,
    createSaleProduct,
    recordCameraSale,
    filterSales,
  };
}
