"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  type ReactNode,
} from "react";
import { usePathname, useRouter } from "next/navigation";
import {
  dashboardPageForLegacyHash,
  dashboardPageForPath,
  dashboardPathForPage,
} from "@/components/dashboard/navigation-routes";

export const dashboardPages = [
  "overview",
  "traffic",
  "events",
  "zones",
  "finance",
  "sales",
  "ai-sales",
  "ai-usage",
  "alerts",
  "admin",
  "calibration",
  "cameras",
  "owner",
  "assistant",
  "reports",
  "settings",
] as const;

export type DashboardPage = (typeof dashboardPages)[number];

interface DashboardNavigationValue {
  activePage: DashboardPage;
  setActivePage: (page: DashboardPage) => void;
}

const DashboardNavigationContext =
  createContext<DashboardNavigationValue | null>(null);

export function DashboardNavigationProvider({
  children,
}: {
  children: ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const activePage =
    dashboardPageForPath(pathname) ?? "overview";

  useEffect(() => {
    const resolveLegacyHash = () => {
      const legacyPage = dashboardPageForLegacyHash(window.location.hash);
      if (legacyPage && window.location.pathname !== dashboardPathForPage(legacyPage)) {
        router.replace(dashboardPathForPage(legacyPage), { scroll: false });
      }
    };
    resolveLegacyHash();
    window.addEventListener("hashchange", resolveLegacyHash);
    return () => window.removeEventListener("hashchange", resolveLegacyHash);
  }, [pathname, router]);

  const selectPage = useCallback((page: DashboardPage) => {
    router.push(dashboardPathForPage(page), { scroll: false });
  }, [router]);

  return (
    <DashboardNavigationContext.Provider
      value={{ activePage, setActivePage: selectPage }}
    >
      {children}
    </DashboardNavigationContext.Provider>
  );
}

export function useDashboardNavigation() {
  const context = useContext(DashboardNavigationContext);
  if (!context) {
    throw new Error(
      "useDashboardNavigation must be used within DashboardNavigationProvider.",
    );
  }
  return context;
}
