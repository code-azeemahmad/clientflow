"use client";

import { ConfirmAction } from "@/components/ui/ConfirmAction";
import {
  useMeQuery,
  useStopRecurrenceMutation,
  type RequestOut,
} from "@/lib/api/generated";
import { todayIn } from "@/lib/format";
import { errorMessage } from "@/lib/forms";
import { EVERY_LABEL, nextSendText } from "@/lib/requests/recurrence";

/** For a request of a running series, closed ones included: the series outlives each request. */
export function StopRecurrence({ request }: { request: RequestOut }) {
  const [stop, { isLoading, error }] = useStopRecurrenceMutation();
  const { data: me } = useMeQuery();
  const { recurrence } = request;
  if (!recurrence?.active || !recurrence.next_send_on || !me) return null;
  const next = nextSendText(recurrence.next_send_on, todayIn(me.firm.timezone));

  return (
    <ConfirmAction
      id="stop-recurrence"
      title={`Repeats ${EVERY_LABEL[recurrence.every].toLowerCase()}`}
      description={`Next request to ${request.client.display_name}: ${next}. It is created and emailed by itself. Stopping does not change this request.`}
      trigger="Stop repeating"
      question="Stop creating new requests?"
      confirm="Stop repeating"
      keep="Keep repeating"
      busy={isLoading}
      error={error ? errorMessage(error) : undefined}
      onConfirm={() => void stop({ requestId: request.id })}
    />
  );
}
