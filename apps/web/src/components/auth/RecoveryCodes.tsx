"use client";

import { Copy, Download } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";

type CopyState = "idle" | "copied" | "failed";

/**
 * Shown once, right after enrolment: the API never returns these codes again, and two-factor
 * is already on. Until the user confirms they saved them, leaving the page asks first.
 */
export function RecoveryCodes({
  codes,
  onDone,
}: {
  codes: string[];
  onDone: () => void;
}) {
  const [saved, setSaved] = useState(false);
  const [copyState, setCopyState] = useState<CopyState>("idle");
  const checkboxId = useId();
  const text = `ClientFlow recovery codes. Each works once.\n\n${codes.join("\n")}\n`;

  useEffect(() => {
    if (saved) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [saved]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "clientflow-recovery-codes.txt";
    link.click();
    // Revoking at once can cancel the download in some browsers.
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <div className="flex flex-col gap-4">
      <PageHeading focus>Save your recovery codes</PageHeading>
      <p className="text-sm text-muted">
        If you lose your phone, each code lets you sign in once. This is the
        only time we show them.
      </p>
      <ul
        aria-label="Recovery codes"
        className="grid grid-cols-2 gap-2 rounded-control border border-border bg-canvas p-3 font-mono text-sm"
      >
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ul>
      <div className="flex gap-2">
        <Button variant="secondary" onClick={copy}>
          <Copy aria-hidden className="size-4" />
          Copy
        </Button>
        <Button variant="secondary" onClick={download}>
          <Download aria-hidden className="size-4" />
          Download
        </Button>
      </div>
      {copyState === "copied" ? (
        <Alert tone="success">Copied to the clipboard.</Alert>
      ) : null}
      {copyState === "failed" ? (
        <Alert tone="danger">
          Copying didn&apos;t work here. Download the codes or write them down.
        </Alert>
      ) : null}
      <div className="flex items-start gap-2 text-sm">
        <input
          id={checkboxId}
          type="checkbox"
          className="mt-1 size-4 accent-brand"
          checked={saved}
          onChange={(event) => setSaved(event.target.checked)}
        />
        <label htmlFor={checkboxId}>
          I&apos;ve saved these codes somewhere safe.
        </label>
      </div>
      <Button disabled={!saved} onClick={onDone}>
        Continue
      </Button>
    </div>
  );
}
