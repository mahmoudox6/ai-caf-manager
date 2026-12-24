"use client";

import { DashboardSidebar } from "@/components/dashboard/sidebar";
import { DashboardHeader } from "@/components/dashboard/header";
import { DashboardContent } from "@/components/dashboard/content";
import { SidebarProvider } from "@/components/ui/sidebar";
import { AuthGate } from "@/components/auth-gate";
import { DashboardNavigationProvider } from "@/components/dashboard/navigation-context";
import { DashboardDataProvider } from "@/components/dashboard/data-context";
import { OnboardingGate } from "@/components/onboarding-gate";
import { AdminSessionProvider } from "@/components/dashboard/admin-session-context";

export function DashboardShell() {
  return (
    <AuthGate>
      <OnboardingGate>
        <DashboardNavigationProvider>
          <AdminSessionProvider>
            <DashboardDataProvider>
              <SidebarProvider className="min-h-svh bg-background">
                <DashboardSidebar />
                <div className="h-svh min-w-0 flex-1 overflow-hidden bg-background">
                  <div className="flex h-full w-full flex-col overflow-hidden bg-background">
                    <DashboardHeader />
                    <DashboardContent />
                  </div>
                </div>
              </SidebarProvider>
            </DashboardDataProvider>
          </AdminSessionProvider>
        </DashboardNavigationProvider>
      </OnboardingGate>
    </AuthGate>
  );
}
