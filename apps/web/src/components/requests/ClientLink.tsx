"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import type { PortalLinkOut } from "@/lib/api/generated";
import { formatDate } from "@/lib/format";

/** The client's link, shown once, with a copy button. */
export function ClientLink({
  link,
  clientName,
}: {
  link: PortalLinkOut;
  clientName: string;
}) {
  const [copied, setCopied] = useState<"yes" | "failed">();

  async function copy() {
    try {
      await navigator.clipboard.writeText(link.url);
      setCopied("yes");
    } catch {
      setCopied("failed"); // clipboard blocked: the field can still be selected
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <Alert tone="info">
        Copy this link now and send it to {clientName}. For security it is shown
        only once. Anyone who has it can open the request until{" "}
        {formatDate(link.expires_at)}.
      </Alert>
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-0 flex-1 basis-64">
          <TextField
            label="Client link"
            readOnly
            value={link.url}
            onFocus={(event) => event.target.select()}
          />
        </div>
        <Button variant="secondary" onClick={() => void copy()}>
          Copy link
        </Button>
      </div>
      <p role="status" className="text-sm text-muted">
        {copied === "yes"
          ? "Link copied."
          : copied === "failed"
            ? "Couldn't copy it. Select the link and copy it yourself."
            : ""}
      </p>
    </div>
  );
}
