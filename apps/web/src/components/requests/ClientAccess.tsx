"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import {
  usePreviewPortalMutation,
  useRemindMutation,
  useRotatePortalLinkMutation,
  useSendRequestMutation,
  type LinkEmailOut,
  type RequestOut,
} from "@/lib/api/generated";
import { errorMessage, statusOf } from "@/lib/forms";
import { isClosed } from "@/lib/status";

const REMINDER_LIMIT =
  "You can send one reminder an hour by hand, and emails have a daily limit. Try again later.";

/**
 * Send a draft, email the client a reminder or a new link, or see what the client sees. The link goes out
 * by email only: staff never see it.
 */
export function ClientAccess({ request }: { request: RequestOut }) {
  const router = useRouter();
  const [send, sending] = useSendRequestMutation();
  const [rotate, rotating] = useRotatePortalLinkMutation();
  const [preview, previewing] = usePreviewPortalMutation();
  const [remind, reminding] = useRemindMutation();
  const [notice, setNotice] = useState<string>();
  const [replacing, setReplacing] = useState(false);
  const [error, setError] = useState<string>();
  const draft = request.status === "draft";
  const chasing = !draft && !isClosed(request.status);
  const name = request.client.display_name;

  async function run(call: () => Promise<void>) {
    setError(undefined);
    setNotice(undefined);
    try {
      await call();
    } catch (callError) {
      setError(errorMessage(callError));
    }
  }

  function announce(status: LinkEmailOut["email_status"], what: string) {
    setNotice(
      status === "suppressed"
        ? "Demo practices send no email. Open it under “Emails to the client” to see what they would get."
        : `We are emailing ${name} ${what}.`,
    );
  }

  const sendIt = () =>
    run(async () => {
      const sent = await send({ requestId: request.id }).unwrap();
      announce(sent.email_status, "a private link");
    });

  const replaceIt = () =>
    run(async () => {
      const sent = await rotate({ requestId: request.id }).unwrap();
      announce(sent.email_status, "a new private link");
      setReplacing(false);
    });

  async function remindNow() {
    setError(undefined);
    setNotice(undefined);
    const { data, error: failed } = await remind({ requestId: request.id });
    if (data) announce(data.email_status, "a reminder");
    else if (failed)
      setError(
        statusOf(failed) === 429 ? REMINDER_LIMIT : errorMessage(failed),
      );
  }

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
      {notice ? <Alert tone="info">{notice}</Alert> : null}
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
          {chasing ? (
            <Button
              variant="secondary"
              loading={reminding.isLoading}
              onClick={() => void remindNow()}
            >
              Send reminder now
            </Button>
          ) : null}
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
