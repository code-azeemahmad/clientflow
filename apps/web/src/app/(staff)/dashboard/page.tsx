import type { Metadata } from "next";

import { Dashboard } from "@/components/dashboard/Dashboard";

export const metadata: Metadata = { title: "Dashboard · ClientFlow" };

export default function DashboardPage() {
  return <Dashboard />;
}
