import {
  Analytics01Icon,
  ArtificialIntelligence01Icon,
  Camera01Icon,
  Calendar03Icon,
  Cash01Icon,
  Chair01Icon,
  DashboardSquare01Icon,
  Restaurant01Icon,
  ShoppingBag01Icon,
} from "@hugeicons/core-free-icons";
import type { DashboardPage } from "@/components/dashboard/navigation-context";

export interface DashboardNavigationItem {
  page: DashboardPage;
  icon: typeof DashboardSquare01Icon;
  titleKey:
    | "cafeOverview"
    | "customerTraffic"
    | "entryLog"
    | "seatingZones"
    | "financeOperations"
    | "sales"
    | "aiSalesMonitor"
    | "aiUsageBilling"
    | "alerts"
    | "cameraManagement"
    | "locations"
    | "aiAssistant"
    | "dailyReport"
    | "settings"
    | "adminDashboard";
}

export interface DashboardNavigationGroup {
  id: "overview" | "operations" | "smartTools" | "management" | "platform";
  titleKey:
    | "overviewGroup"
    | "operationsGroup"
    | "smartToolsGroup"
    | "managementGroup"
    | "platformGroup";
  pages: DashboardPage[];
}

export const dashboardNavigationItems: DashboardNavigationItem[] = [
  {
    page: "overview",
    icon: DashboardSquare01Icon,
    titleKey: "cafeOverview",
  },
  {
    page: "traffic",
    icon: Analytics01Icon,
    titleKey: "customerTraffic",
  },
  {
    page: "zones",
    icon: Chair01Icon,
    titleKey: "seatingZones",
  },
  {
    page: "finance",
    icon: Cash01Icon,
    titleKey: "financeOperations",
  },
  {
    page: "sales",
    icon: ShoppingBag01Icon,
    titleKey: "sales",
  },
  {
    page: "ai-sales",
    icon: ArtificialIntelligence01Icon,
    titleKey: "aiSalesMonitor",
  },
  {
    page: "ai-usage",
    icon: Cash01Icon,
    titleKey: "aiUsageBilling",
  },
  {
    page: "alerts",
    icon: Analytics01Icon,
    titleKey: "alerts",
  },
  {
    page: "cameras",
    icon: Camera01Icon,
    titleKey: "cameraManagement",
  },
  {
    page: "owner",
    icon: Restaurant01Icon,
    titleKey: "locations",
  },
  {
    page: "assistant",
    icon: ArtificialIntelligence01Icon,
    titleKey: "aiAssistant",
  },
  {
    page: "reports",
    icon: Calendar03Icon,
    titleKey: "dailyReport",
  },
  {
    page: "settings",
    icon: DashboardSquare01Icon,
    titleKey: "settings",
  },
  {
    page: "admin",
    icon: DashboardSquare01Icon,
    titleKey: "adminDashboard",
  },
];

export const dashboardNavigationGroups: DashboardNavigationGroup[] = [
  { id: "overview", titleKey: "overviewGroup", pages: ["overview"] },
  {
    id: "operations",
    titleKey: "operationsGroup",
    pages: ["traffic", "zones", "sales", "finance"],
  },
  {
    id: "smartTools",
    titleKey: "smartToolsGroup",
    pages: ["ai-sales", "assistant", "alerts"],
  },
  {
    id: "management",
    titleKey: "managementGroup",
    pages: ["cameras", "owner", "reports", "settings"],
  },
  {
    id: "platform",
    titleKey: "platformGroup",
    pages: ["ai-usage", "admin"],
  },
];
