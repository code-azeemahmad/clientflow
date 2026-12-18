"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import {
  api,
  usePreviewPortalMutation,
  type PortalLinkOut,
  type RequestOut,
} from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";
import { useAppDispatch } from "@/store";

import { ClientLink } from "./ClientLink";

// Untracked: the store never holds the answer, which carries the link.
const UNTRACKED = { track: false } as const;

/**
 * Send a draft, replace the client's link, or see what the client sees. The API gives a link
 * once; it is kept only in this component.
 * TODO(T5.1): the link goes out by email and the API stops returning it; drop `ClientLink`.
 */
export function ClientAccess({ request }: { request: RequestOut }) {
  const router = useRouter();
  const dispatch = useAppDispatch();
  const [linking, setLinking] = useState(false);
  const [preview, previewing] = usePreviewPortalMutation();
  const [link, setLink] = useState<PortalLinkOut>();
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

  async function runLink(call: () => Promise<void>) {
    setLinking(true);
    await run(call);
    setLinking(false);
  }

  const sendIt = () =>
    runLink(async () => {
      const { url, expires_at } = await dispatch(
        api.endpoints.sendRequest.initiate(
          { requestId: request.id },
          UNTRACKED,
        ),
      ).unwrap();
      setLink({ url, expires_at });
    });

  const replaceIt = () =>
    runLink(async () => {
      setLink(
        await dispatch(
          api.endpoints.rotatePortalLink.initiate(
            { requestId: request.id },
            UNTRACKED,
          ),
        ).unwrap(),
      );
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
      {link ? <ClientLink link={link} clientName={name} /> : null}
      {replacing ? (
        <div
          role="group"
          aria-label="Replace the client's link?"
          className="flex flex-wrap items-center gap-2"
        >
          <span className="text-sm">
            The current link stops working at once. Replace it?
          </span>
          <Button
            variant="danger"
            autoFocus
            loading={linking}
            onClick={() => void replaceIt()}
          >
            Replace link
          </Button>
          <Button variant="ghost" onClick={() => setReplacing(false)}>
            Keep it
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          {draft ? (
            <Button loading={linking} onClick={() => void sendIt()}>
              Send to client
            </Button>
          ) : (
            <Button variant="secondary" onClick={() => setReplacing(true)}>
              Get a new link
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
