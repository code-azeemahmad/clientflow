"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";
import { useStartPortalSessionMutation } from "@/lib/api/generated";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { errorMessage, statusOf } from "@/lib/forms";

import { PortalNotice } from "./PortalNotice";

/**
 * Exchanges the link token for a session when the button is pressed, never on load: mail
 * scanners open links and run scripts. The token stays in the address bar until then, so the
 * page can be refreshed or opened in another browser; `replace` then takes it out.
 */
export function OpenRequest({ token }: { token: string }) {
  const router = useRouter();
  const ensureCsrf = useEnsureCsrf();
  const [start] = useStartPortalSessionMutation();
  const [opening, setOpening] = useState(false);
  const [badLink, setBadLink] = useState(false);
  const [error, setError] = useState<string>();

  async function open() {
    setError(undefined);
    setOpening(true);
    try {
      await ensureCsrf();
      await start({ sessionStart: { token } }).unwrap();
      router.replace("/p/request"); // still `opening`: the button stays busy until it shows
    } catch (startError) {
      setOpening(false);
      if (statusOf(startError) === 404) setBadLink(true);
      else setError(errorMessage(startError));
    }
  }

  if (badLink) return <PortalNotice kind="bad_link" />;
  return (
    <div className="flex flex-col gap-4 rounded-card border border-border bg-surface p-6 shadow-card">
      <PageHeading>Your accountant needs some documents from you</PageHeading>
      <p className="text-muted">
        See what is needed and send it from this device. You don&apos;t need an
        account.
      </p>
      {error ? <Alert tone="danger">{error}</Alert> : null}
      <Button size="touch" loading={opening} onClick={() => void open()}>
        Open my request
      </Button>
    </div>
  );
}
