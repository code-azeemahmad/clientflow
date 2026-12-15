import type { Metadata } from "next";
import { Suspense } from "react";

import { SettingsTabs } from "@/components/settings/SettingsTabs";

export const metadata: Metadata = { title: "Settings · ClientFlow" };

// SettingsTabs reads the tab from the URL with useSearchParams, which needs a Suspense
// boundary in a prerendered page. The staff gate shows "Loading…" until /auth/me answers.
export default function SettingsPage() {
  return (
    <Suspense fallback={null}>
      <SettingsTabs />
    </Suspense>
  );
}
