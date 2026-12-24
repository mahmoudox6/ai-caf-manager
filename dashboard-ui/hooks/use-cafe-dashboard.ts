"use client";

import { useCallback, useEffect, useState } from "react";
import { useLocations } from "./use-locations";
import { useAlerts } from "./use-alerts";
import { useTraffic } from "./use-traffic";
import { useFinance } from "./use-finance";
import { useSales } from "./use-sales";
import { useOccupancy } from "./use-occupancy";
import type { DashboardPage } from "@/components/dashboard/navigation-context";

export interface HourlyCount {
  hour: string;
  entries: number;
  exits: number;
}

export interface CafeSummary {
  date: string;
  entries: number;
  exits: number;
  opening_occupancy: number;
  closing_occupancy: number;
  live_occupancy: number;
  peak_occupancy: number;
  hourly: HourlyCount[];
  peak_hours: HourlyCount[];
}

export interface CrossingEvent {
  id: number;
  track_id: number | null;
  direction: "ENTER" | "EXIT";
  event_time: string;
  occupancy: number;
  camera_id: string;
}

export interface FinanceReport {
  date: string;
  completed_orders: number;
  canceled_orders: number;
  canceled_order_total_cents: number;
  gross_sales_cents: number;
  discounts_cents: number;
  tax_cents: number;
  refunds_cents: number;
  net_sales_cents: number;
  captured_payments_cents: number;
  payment_breakdown: Array<{
    method: string;
    captured_cents: number;
    refunded_cents: number;
    net_cents: number;
  }>;
  cash_drawer: {
    opening_cash_cents: number;
    expected_cash_cents: number;
    counted_cash_cents: number;
    discrepancy_cents: number;
    discrepancy_flag: boolean;
    note: string;
    reconciled_at: string;
  } | null;
}

export interface OperationsReport {
  date: string;
  completed_orders: number;
  timed_orders: number;
  average_service_seconds: number | null;
  peak_order_hour: string | null;
  table_turnover: Array<{ table_id: string; completed_orders: number }>;
  staff_performance: Array<{
    staff_id: string;
    completed_orders: number;
    timed_orders: number;
    average_service_seconds: number | null;
  }>;
}

export interface SalesProduct {
  product_id: string;
  name: string;
  category: string;
  unit_price_cents: number;
  sale_count: number;
  units_sold: number;
  revenue_cents: number;
  last_sold_at: string | null;
  camera_ids: string[];
}

export interface SalesReport {
  date: string;
  location_id: string;
  total_units: number;
  sale_count: number;
  product_count: number;
  camera_count: number;
  top_product: SalesProduct | null;
  products: SalesProduct[];
  cameras: Array<{ camera_id: string; units_sold: number }>;
  hourly: Array<{ hour: string; units: number }>;
}

export interface ZoneOccupancy {
  location_id: string;
  camera_id: string;
  zone_id: string;
  name: string;
  occupancy: number;
  updated_at: string;
}

export interface CafeLocation {
  location_id: string;
  cafe_id: string;
  name: string;
  status: string;
}

export interface CafeAlert {
  id: number;
  location_id: string;
  type:
    | "sales_mismatch"
    | "cash_discrepancy"
    | "camera_offline"
    | "over_capacity"
    | "unknown_product";
  severity: "info" | "warning" | "critical";
  status: "active" | "acknowledged" | "resolved";
  title: string;
  explanation: string;
  suggested_action: string;
  source_page: "sales" | "finance" | "ai-sales" | "traffic";
  source_id: string | null;
  details: Record<string, string | number | null>;
  created_at: string;
  updated_at: string;
  acknowledged_at: string | null;
  resolved_at: string | null;
}

export interface CafeAlertSettings {
  location_id: string;
  sales_difference_percent: number;
  sales_difference_cents: number;
  cash_discrepancy_cents: number;
  camera_heartbeat_timeout_seconds: number;
  occupancy_capacity: number | null;
  updated_at: string | null;
}

export interface PosImportPayload {
  source: string;
  location_id?: string;
  orders?: Array<Record<string, unknown>>;
  payments?: Array<Record<string, unknown>>;
  refunds?: Array<Record<string, unknown>>;
}

export interface CreateSaleProductPayload {
  name: string;
  category: string;
  unit_price_cents: number;
}

export interface RecordCameraSalePayload {
  product_id: string;
  camera_id: "camera-1" | "camera-2";
  quantity: number;
}

export type DashboardSection =
  | "summary"
  | "events"
  | "finance"
  | "operations"
  | "sales"
  | "zones"
  | "locations";

type SectionState = Record<DashboardSection, boolean>;
type SectionErrors = Record<DashboardSection, string | null>;
type SectionUpdatedAt = Record<DashboardSection, string | null>;

function localDateValue(): string {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 10);
}

export function useCafeDashboard(page: DashboardPage) {
  const [date, setDate] = useState(localDateValue);
  const [locationId, setLocationId] = useState("main");
  const locationData = useLocations();
  const refreshLocations = locationData.refresh;
  const trafficData = useTraffic(locationId, date);
  const financeData = useFinance(locationId, date);
  const salesData = useSales(locationId, date);
  const occupancyData = useOccupancy(locationId);
  const alertData = useAlerts(locationId, date);
  const {
    summary,
    events,
    refreshSummary,
    refreshEvents,
  } = trafficData;
  const {
    finance,
    operations,
    refreshFinance,
    refreshOperations,
    reconcileCash: submitCashReconciliation,
    importPosData: submitPosImport,
  } = financeData;
  const {
    sales,
    refreshSales,
    createSaleProduct: submitSaleProduct,
    recordCameraSale: submitCameraSale,
    filterSales,
  } = salesData;
  const { zones, refreshZones, reconcile: submitOccupancyReconciliation } =
    occupancyData;
  const refreshAlerts = alertData.refreshAlerts;
  const [sectionLoading, setSectionLoading] = useState<SectionState>({
    summary: true,
    events: true,
    finance: true,
    operations: true,
    sales: true,
    zones: true,
    locations: true,
  });
  const [sectionErrors, setSectionErrors] = useState<SectionErrors>({
    summary: null,
    events: null,
    finance: null,
    operations: null,
    sales: null,
    zones: null,
    locations: null,
  });
  const [sectionUpdatedAt, setSectionUpdatedAt] =
    useState<SectionUpdatedAt>({
      summary: null,
      events: null,
      finance: null,
      operations: null,
      sales: null,
      zones: null,
      locations: null,
    });
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    const onboardingLocation = window.sessionStorage.getItem(
      "cafe-onboarding-location",
    );
    window.sessionStorage.removeItem("cafe-onboarding-location");
    if (onboardingLocation) {
      void Promise.resolve().then(() => setLocationId(onboardingLocation));
    }
  }, []);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    const refreshSection = async (
      section: DashboardSection,
      load: () => Promise<void>,
    ) => {
      if (signal?.aborted) return;
      setSectionLoading((previous) => ({ ...previous, [section]: true }));
      try {
        await load();
        if (signal?.aborted) return;
        setSectionErrors((previous) => ({
          ...previous,
          [section]: null,
        }));
        setSectionUpdatedAt((previous) => ({
          ...previous,
          [section]: new Date().toISOString(),
        }));
      } catch (caught) {
        if (signal?.aborted) return;
        setSectionErrors((previous) => ({
          ...previous,
          [section]:
            caught instanceof Error
              ? caught.message
              : "Could not load dashboard data.",
        }));
      } finally {
        if (!signal?.aborted) {
          setSectionLoading((previous) => ({
            ...previous,
            [section]: false,
          }));
        }
      }
    };

    const requests: Promise<void>[] = [
      refreshSection("locations", () => refreshLocations(signal)),
      refreshAlerts(signal),
    ];
    if (["overview", "traffic", "events", "reports"].includes(page)) {
      requests.push(refreshSection("summary", () => refreshSummary(signal)));
    }
    if (["traffic", "events"].includes(page)) {
      requests.push(refreshSection("events", () => refreshEvents(signal)));
    }
    if (["overview", "finance", "reports"].includes(page)) {
      requests.push(refreshSection("finance", () => refreshFinance(signal)));
    }
    if (page === "finance") {
      requests.push(refreshSection("operations", () => refreshOperations(signal)));
    }
    if (["overview", "sales", "reports"].includes(page)) {
      requests.push(refreshSection("sales", () => refreshSales(signal)));
    }
    if (page === "zones") {
      requests.push(refreshSection("zones", () => refreshZones(signal)));
    }
    await Promise.allSettled(requests);
    if (!signal?.aborted) setRefreshing(false);
  }, [
    page,
    refreshEvents,
    refreshFinance,
    refreshLocations,
    refreshOperations,
    refreshSales,
    refreshSummary,
    refreshAlerts,
    refreshZones,
  ]);

  useEffect(() => {
    const controller = new AbortController();
    const handleLocationsChanged = () => void refresh(controller.signal);
    const handleVisibilityChange = () => {
      if (!document.hidden) {
        void refresh(controller.signal);
      }
    };
    void Promise.resolve().then(() => refresh(controller.signal));
    const timer = window.setInterval(() => {
      if (!document.hidden) {
        void refresh(controller.signal);
      }
    }, 30000);
    window.addEventListener("cafe-locations-changed", handleLocationsChanged);
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      window.removeEventListener("cafe-locations-changed", handleLocationsChanged);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [refresh]);

  const refreshFromButton = useCallback(async () => {
    setRefreshing(true);
    try {
      await refresh();
    } finally {
      setRefreshing(false);
    }
  }, [refresh]);

  const reconcile = useCallback(
    async (occupancy: number) => {
      await submitOccupancyReconciliation(occupancy);
      await refresh();
    },
    [refresh, submitOccupancyReconciliation]
  );

  const reconcileCash = useCallback(
    async (
      openingCashCents: number,
      countedCashCents: number,
      note: string,
    ) => {
      await submitCashReconciliation(openingCashCents, countedCashCents, note);
      await refresh();
    },
    [refresh, submitCashReconciliation]
  );

  const importPosData = useCallback(
    async (payload: PosImportPayload) => {
      await submitPosImport(payload);
      await refresh();
    },
    [refresh, submitPosImport]
  );

  const createSaleProduct = useCallback(
    async (payload: CreateSaleProductPayload) => {
      await submitSaleProduct(payload);
      await refresh();
    },
    [refresh, submitSaleProduct],
  );

  const recordCameraSale = useCallback(
    async (payload: RecordCameraSalePayload) => {
      await submitCameraSale(payload);
      await refresh();
    },
    [refresh, submitCameraSale],
  );

  return {
    date,
    setDate,
    locationId,
    setLocationId,
    locations: locationData.locations,
    ownerName: locationData.ownerName,
    cafeName: locationData.cafeName,
    currency: locationData.currency,
    integrations: locationData.integrations,
    summary,
    events,
    finance,
    operations,
    sales,
    zones,
    alerts: alertData.alerts,
    alertSettings: alertData.alertSettings,
    alertsLoading: alertData.alertsLoading,
    alertsError: alertData.alertsError,
    activeAlertCount: alertData.alerts.filter((alert) => alert.status === "active").length,
    loading: sectionLoading.summary,
    sectionLoading,
    sectionErrors,
    sectionUpdatedAt,
    refreshing,
    error:
      Object.values(sectionErrors).find((message) => message !== null) ?? null,
    refresh: refreshFromButton,
    reconcile,
    reconcileCash,
    importPosData,
    createSaleProduct,
    recordCameraSale,
    filterSales,
    acknowledgeAlert: alertData.acknowledgeAlert,
    saveAlertSettings: alertData.saveAlertSettings,
    refreshAlerts,
  };
}
