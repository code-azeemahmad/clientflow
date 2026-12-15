"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Tabs, panelId, tabId, type TabItem } from "@/components/ui/Tabs";
import { useGetFirmSettingsQuery, useMeQuery } from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

import { FirmSettingsForm } from "./FirmSettingsForm";
import { InvitesPanel } from "./InvitesPanel";
import { MembersPanel } from "./MembersPanel";

export type SettingsTab = "firm" | "members";

const TABS: readonly TabItem<SettingsTab>[] = [
  { id: "firm", label: "Practice" },
  { id: "members", label: "Members" },
];

function tabFrom(value: string | null): SettingsTab {
  return value === "members" ? "members" : "firm";
}

/**
 * The tab lives in the URL (`?tab=members`), so it is shareable and survives a reload. A
 * navigation that changes it (the sidebar's Settings link, Back) resyncs the local copy.
 */
export function SettingsTabs() {
  const urlTab = tabFrom(useSearchParams().get("tab"));
  const [tab, setTab] = useState(urlTab);
  const [lastUrlTab, setLastUrlTab] = useState(urlTab);
  if (urlTab !== lastUrlTab) {
    setLastUrlTab(urlTab);
    setTab(urlTab);
  }
  const { data: me } = useMeQuery();

  function select(next: SettingsTab) {
    setTab(next);
    // No navigation: Next keeps useSearchParams in step with replaceState.
    window.history.replaceState(
      null,
      "",
      next === "firm" ? "/settings" : `/settings?tab=${next}`,
    );
  }

  if (!me) return null;
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">Settings</h1>
      <Tabs label="Settings" tabs={TABS} selected={tab} onSelect={select} />
      <div
        role="tabpanel"
        id={panelId(tab)}
        aria-labelledby={tabId(tab)}
        tabIndex={0}
        className="focus:outline-none"
      >
        {tab === "firm" ? <FirmPanel canEdit={me.role === "owner"} /> : null}
        {tab === "members" ? (
          <div className="flex flex-col gap-8">
            <MembersPanel me={me} />
            {me.role === "owner" ? <InvitesPanel me={me} /> : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function FirmPanel({ canEdit }: { canEdit: boolean }) {
  const { data, error, isLoading } = useGetFirmSettingsQuery();
  if (isLoading) return <p className="text-sm text-muted">Loading settings…</p>;
  if (error || !data) return <Alert tone="danger">{errorMessage(error)}</Alert>;
  return <FirmSettingsForm settings={data} canEdit={canEdit} />;
}
