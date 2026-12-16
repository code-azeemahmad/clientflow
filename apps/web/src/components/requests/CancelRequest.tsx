"use client";

import { useState } from "react";

import { ConfirmAction } from "@/components/ui/ConfirmAction";
import { useCancelRequestMutation, type RequestOut } from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

/** Cancel after an inline confirmation; a cancelled request can no longer change. */
export function CancelRequest({ request }: { request: RequestOut }) {
  const [cancel, { isLoading }] = useCancelRequestMutation();
  const [error, setError] = useState<string>();

  async function run() {
    setError(undefined);
    try {
      await cancel({ requestId: request.id }).unwrap();
    } catch (cancelError) {
      setError(errorMessage(cancelError));
    }
  }

  return (
    <ConfirmAction
      id="cancel-request"
      title="Cancel request"
      description="Reminders stop and the request can no longer change. Documents already received are kept."
      trigger="Cancel request"
      question={`Cancel ${request.title}?`}
      confirm="Cancel request"
      keep="Keep it"
      busy={isLoading}
      error={error}
      onConfirm={() => void run()}
    />
  );
}
