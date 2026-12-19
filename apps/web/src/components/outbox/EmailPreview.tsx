"use client";

import { useRouter } from "next/navigation";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { useEmailHtmlQuery } from "@/lib/api/emailPreview";
import { usePreviewPortalMutation, type EmailOut } from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

/**
 * The email as the client gets it. The empty `sandbox` gives it no scripts, forms, links out or
 * access to this page. Its private link is left out: "Open as client" takes its place.
 */
export function EmailPreview({
  email,
  onClose,
}: {
  email: EmailOut;
  onClose: () => void;
}) {
  const router = useRouter();
  const html = useEmailHtmlQuery(email.id);
  const [preview, previewing] = usePreviewPortalMutation();
  const error = html.error ?? previewing.error;
  const requestId = email.request_id;
  const note =
    email.status === "queued"
      ? "Not sent yet. This is what it would say now."
      : email.reason
        ? "This email was not sent. The documents it lists may have changed since."
        : undefined;

  async function openAsClient(id: string) {
    const opened = await preview({ requestId: id });
    if (opened.data) router.push(`${opened.data.redirect}?request=${id}`);
  }

  return (
    <Dialog title={email.subject} onClose={onClose} wide>
      <p className="text-sm break-words text-muted">To {email.to_email}</p>
      {note ? <p className="text-sm">{note}</p> : null}
      {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      {html.isLoading ? <p className="text-sm text-muted">Loading…</p> : null}
      {html.data ? (
        <iframe
          title="Email preview"
          sandbox=""
          referrerPolicy="no-referrer"
          srcDoc={html.data}
          className="h-[60vh] w-full rounded-control border border-border bg-white"
        />
      ) : null}
      {requestId ? (
        <div>
          <Button
            variant="secondary"
            loading={previewing.isLoading}
            onClick={() => void openAsClient(requestId)}
          >
            Open as client
          </Button>
        </div>
      ) : null}
    </Dialog>
  );
}
