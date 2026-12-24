"use client";

import { createContext, useContext, type ReactNode } from "react";
import { useCafeDashboard } from "@/hooks/use-cafe-dashboard";
import { useDashboardNavigation } from "./navigation-context";

type DashboardData = ReturnType<typeof useCafeDashboard>;

const DashboardDataContext = createContext<DashboardData | null>(null);

export function DashboardDataProvider({ children }: { children: ReactNode }) {
  const { activePage } = useDashboardNavigation();
  const dashboardData = useCafeDashboard(activePage);

  return (
    <DashboardDataContext.Provider value={dashboardData}>
      {children}
    </DashboardDataContext.Provider>
  );
}

export function useDashboardData() {
  const context = useContext(DashboardDataContext);
  if (!context) {
    throw new Error(
      "useDashboardData must be used within DashboardDataProvider.",
    );
  }
  return context;
}
