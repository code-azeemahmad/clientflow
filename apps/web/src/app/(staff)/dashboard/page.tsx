import type { Metadata } from "next";

export const metadata: Metadata = { title: "Dashboard · ClientFlow" };

// Placeholder: the dashboard is built with the core domain (P3).
export default function DashboardPage() {
  return (
    <div className="flex flex-col gap-2">
      <h1 className="text-2xl font-semibold">Dashboard</h1>
      <p className="text-sm text-muted">
        Your clients and requests will appear here.
      </p>
    </div>
  );
}
