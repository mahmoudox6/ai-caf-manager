import type { DashboardPage } from "@/components/dashboard/navigation-context";

const routeByPage: Record<DashboardPage, string> = {
  overview: "/dashboard/overview",
  traffic: "/dashboard/traffic",
  events: "/dashboard/traffic/events",
  zones: "/dashboard/seating",
  finance: "/dashboard/finance",
  sales: "/dashboard/sales",
  "ai-sales": "/dashboard/ai-sales",
  "ai-usage": "/dashboard/platform/ai-usage",
  alerts: "/dashboard/alerts",
  admin: "/dashboard/platform/admin",
  calibration: "/dashboard/cameras/calibration",
  cameras: "/dashboard/cameras",
  owner: "/dashboard/locations",
  assistant: "/dashboard/assistant",
  reports: "/dashboard/reports",
  settings: "/dashboard/settings",
};

const pageByRoute = Object.fromEntries(
  Object.entries(routeByPage).map(([page, route]) => [route, page]),
) as Record<string, DashboardPage>;

export function dashboardPathForPage(page: DashboardPage): string {
  return routeByPage[page];
}

export function dashboardPageForPath(pathname: string): DashboardPage | null {
  return pageByRoute[pathname] ?? null;
}

export function dashboardPageForLegacyHash(hash: string): DashboardPage | null {
  const page = hash.replace(/^#/, "");
  return Object.hasOwn(routeByPage, page) ? (page as DashboardPage) : null;
}

export function isDashboardPath(pathname: string): boolean {
  return dashboardPageForPath(pathname) !== null || pathname === "/dashboard";
}
