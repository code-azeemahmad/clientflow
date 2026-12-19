"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import {
  usePreviewPortalMutation,
  useRotatePortalLinkMutation,
  useSendRequestMutation,
  type LinkEmailOut,
  type RequestOut,
} from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

/**
 * Send a draft, email the client a new link, or see what the client sees. The link goes out
 * by email only: staff never see it.
 */
export function ClientAccess({ request }: { request: RequestOut }) {
  const router = useRouter();
  const [send, sending] = useSendRequestMutation();
  const [rotate, rotating] = useRotatePortalLinkMutation();
  const [preview, previewing] = usePreviewPortalMutation();
  const [emailed, setEmailed] = useState<LinkEmailOut>();
  const [replacing, setReplacing] = useState(false);
  const [error, setError] = useState<string>();
  const draft = request.status === "draft";
  const name = request.client.display_name;

  async function run(call: () => Promise<void>) {
    setError(undefined);
    try {
      await call();
    } catch (callError) {
      setError(errorMessage(callError));
    }
  }

  const sendIt = () =>
    run(async () => {
      setEmailed(await send({ requestId: request.id }).unwrap());
    });

  const replaceIt = () =>
    run(async () => {
      setEmailed(await rotate({ requestId: request.id }).unwrap());
      setReplacing(false);
    });

  const openPreview = () =>
    run(async () => {
      const { redirect } = await preview({ requestId: request.id }).unwrap();
      router.push(`${redirect}?request=${request.id}`);
    });

  return (
    <Card className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">Client access</h2>
      <p className="text-sm text-muted">
        {draft
          ? `This request is a draft: ${name} has not been asked yet.`
          : `${name} uses a private link to send documents, without an account.`}
      </p>
      {error ? <Alert tone="danger">{error}</Alert> : null}
      {emailed ? (
        <Alert tone="info">
          {emailed.email_status === "suppressed"
            ? "Demo practices send no email. Use “Open as client” to see what they would get."
            : `We are emailing ${name} a private link.`}
        </Alert>
      ) : null}
      {replacing ? (
        <div
          role="group"
          aria-label="Email the client a new link?"
          className="flex flex-wrap items-center gap-2"
        >
          <span className="text-sm">
            The current link stops working at once. Email a new one?
          </span>
          <Button
            variant="danger"
            autoFocus
            loading={rotating.isLoading}
            onClick={() => void replaceIt()}
          >
            Email new link
          </Button>
          <Button variant="ghost" onClick={() => setReplacing(false)}>
            Keep it
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          {draft ? (
            <Button loading={sending.isLoading} onClick={() => void sendIt()}>
              Send to client
            </Button>
          ) : (
            <Button variant="secondary" onClick={() => setReplacing(true)}>
              Email a new link
            </Button>
          )}
          <Button
            variant="secondary"
            loading={previewing.isLoading}
            onClick={() => void openPreview()}
          >
            Open as client
          </Button>
        </div>
      )}
    </Card>
  );
}
