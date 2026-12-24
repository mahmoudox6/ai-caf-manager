"use client";

import * as React from "react";
import Link from "next/link";
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar";
import { HugeiconsIcon } from "@hugeicons/react";
import { ArrowDown01Icon } from "@hugeicons/core-free-icons";
import { BrandLogoMark } from "@/components/brand-logo";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { useI18n } from "@/lib/i18n";
import { useDashboardNavigation } from "@/components/dashboard/navigation-context";
import {
  dashboardNavigationGroups,
  dashboardNavigationItems,
  type DashboardNavigationGroup,
} from "@/components/dashboard/navigation-items";
import { dashboardPathForPage } from "@/components/dashboard/navigation-routes";
import { Badge } from "@/components/ui/badge";
import { useDashboardData } from "@/components/dashboard/data-context";
import { useAdminSession } from "@/components/dashboard/admin-session-context";

export function DashboardSidebar({
  ...props
}: React.ComponentProps<typeof Sidebar>) {
  const { t, direction } = useI18n();
  const { setOpenMobile, state: sidebarState } = useSidebar();
  const { activePage } = useDashboardNavigation();
  const { activeAlertCount, ownerName, cafeName } = useDashboardData();
  const { authenticated: adminAuthenticated } = useAdminSession();
  type GroupId = DashboardNavigationGroup["id"];
  const [groupOverrides, setGroupOverrides] = React.useState<{
    page: typeof activePage;
    groups: Partial<Record<GroupId, boolean>>;
  }>({ page: activePage, groups: {} });
  const renderNavigationItem = (item: (typeof dashboardNavigationItems)[number]) => (
    <SidebarMenuItem key={item.page}>
      <SidebarMenuButton
        render={<Link href={dashboardPathForPage(item.page)} />}
        onClick={() => {
          setOpenMobile(false);
        }}
        isActive={
          activePage === item.page
          || item.page === "traffic" && activePage === "events"
          || item.page === "cameras" && activePage === "calibration"
        }
        tooltip={t(item.titleKey)}
        className="h-9 rounded-lg px-3 text-sm font-medium transition-colors data-active:bg-sidebar-accent data-active:text-primary data-active:font-semibold"
      >
        <HugeiconsIcon icon={item.icon} className="size-[18px]" />
        <span>{t(item.titleKey)}</span>
        {item.page === "alerts" && activeAlertCount > 0 && (
          <Badge
            variant="destructive"
            aria-label={`${activeAlertCount} ${t("activeAlerts")}`}
            className="ms-auto min-w-5 px-1.5 group-data-[collapsible=icon]:absolute group-data-[collapsible=icon]:end-1 group-data-[collapsible=icon]:top-1"
          >
            {activeAlertCount > 99 ? "99+" : activeAlertCount}
          </Badge>
        )}
      </SidebarMenuButton>
    </SidebarMenuItem>
  );

  return (
    <Sidebar
      className="border-0"
      collapsible="icon"
      side={direction === "rtl" ? "right" : "left"}
      {...props}
    >
      <SidebarHeader className="px-5 pb-5 pt-6 group-data-[collapsible=icon]:items-center group-data-[collapsible=icon]:px-2">
        <div className="flex items-center gap-3 overflow-hidden">
          <span className="flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-[#2B1911]/10 bg-[#FAF6F0] dark:border-white/10 group-data-[collapsible=icon]:size-8">
            <BrandLogoMark className="size-full" />
          </span>
          <span className="min-w-0 group-data-[collapsible=icon]:hidden">
            <span className="block truncate text-[15px] font-semibold">
              {ownerName || t("appName")}
            </span>
            <span className="block truncate text-xs text-muted-foreground">
              {cafeName || t("cafeName")}
            </span>
          </span>
        </div>
      </SidebarHeader>

      <SidebarContent className="px-3 group-data-[collapsible=icon]:overflow-y-auto">
        {dashboardNavigationGroups.map((group) => {
          const items = group.pages
            .filter((page) => page !== "admin" || adminAuthenticated)
            .map((page) =>
              dashboardNavigationItems.find((item) => item.page === page),
            )
            .filter(
              (item): item is (typeof dashboardNavigationItems)[number] =>
                item !== undefined,
            );
          if (items.length === 0) return null;
          const selectedPage = activePage === "events" ? "traffic"
            : activePage === "calibration" ? "cameras" : activePage;
          const defaultOpen = group.id === "overview" || group.pages.includes(selectedPage);
          const open = groupOverrides.page === activePage
            ? groupOverrides.groups[group.id] ?? defaultOpen : defaultOpen;
          return (
            <Collapsible
              key={group.id}
              open={sidebarState === "collapsed" || open}
              onOpenChange={(open) =>
                setGroupOverrides((previous) => ({
                  page: activePage,
                  groups: {
                    ...(previous.page === activePage ? previous.groups : {}),
                    [group.id]: open,
                  },
                }))
              }
            >
              <SidebarGroup className="p-0">
                <SidebarGroupLabel className="h-9 p-0 group-data-[collapsible=icon]:hidden">
                  <CollapsibleTrigger className="flex h-9 w-full items-center justify-between rounded-md px-3 text-start text-xs font-medium text-muted-foreground transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                    <span>{t(group.titleKey)}</span>
                    <HugeiconsIcon
                      icon={ArrowDown01Icon}
                      className="size-4 transition-transform data-[panel-open]:rotate-180"
                    />
                  </CollapsibleTrigger>
                </SidebarGroupLabel>
                <CollapsibleContent>
                  <SidebarGroupContent>
                    <SidebarMenu className="gap-1">
                      {items.map(renderNavigationItem)}
                    </SidebarMenu>
                  </SidebarGroupContent>
                </CollapsibleContent>
              </SidebarGroup>
            </Collapsible>
          );
        })}
      </SidebarContent>

    </Sidebar>
  );
}
