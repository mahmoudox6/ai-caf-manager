import { notFound } from "next/navigation";
import { DashboardShell } from "@/components/dashboard/dashboard-shell";
import { isDashboardPath } from "@/components/dashboard/navigation-routes";

export default async function DashboardRoute({
  params,
}: {
  params: Promise<{ segments?: string[] }>;
}) {
  const { segments } = await params;
  const pathname = `/dashboard/${(segments ?? ["overview"]).join("/")}`;
  if (!isDashboardPath(pathname)) notFound();

  return <DashboardShell />;
}
