"use client";

import { useState } from "react";

import { useDocTypeOptions } from "@/components/templates/useDocTypeOptions";
import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import {
  useGetFirmSettingsQuery,
  useRevalidateUploadMutation,
  type RequestItemOut,
  type UploadOut,
} from "@/lib/api/generated";
import { errorMessage, statusOf } from "@/lib/forms";
import { aiReasons } from "@/lib/requests/aiCheck";
import { useAiWait } from "@/lib/requests/useAiWait";
import { AI_CHECKING, AI_DECISION, AI_NOT_CHECKED } from "@/lib/status";

const TOO_MANY =
  "Too many checks for now. A file can be checked again after a minute, and a practice has an hourly and a daily limit.";

/**
 * What the AI check found in a clean file, why, and "Check again". Advice only: staff decide.
 * The reasons are text, not a tooltip, so touch and keyboard users get them too.
 */
export function AiCheck({
  upload,
  item,
  closed,
  refresh,
}: {
  upload: UploadOut;
  item: RequestItemOut;
  closed: boolean;
  refresh: () => unknown;
}) {
  const { data: firm } = useGetFirmSettingsQuery();
  const { options } = useDocTypeOptions();
  const [revalidate, { isLoading }] = useRevalidateUploadMutation();
  const [error, setError] = useState<string>();
  const check = upload.ai_check;
  const checksOn = firm?.ai_enabled !== false; // until settings load, the API decides
  const { waiting, gaveUp, ask } = useAiWait(
    upload,
    checksOn && !closed,
    refresh,
  );
  if (!check && !checksOn) return null;

  const labels = new Map(options.map(({ value, label }) => [value, label]));
  const reasons =
    check && !waiting ? aiReasons(check, item.expected_doc_type, labels) : [];
  const view = waiting
    ? AI_CHECKING
    : check
      ? AI_DECISION[check.decision]
      : AI_NOT_CHECKED;

  async function checkAgain() {
    setError(undefined);
    try {
      await revalidate({ uploadId: upload.id }).unwrap();
      ask();
    } catch (callError) {
      setError(
        statusOf(callError) === 429 ? TOO_MANY : errorMessage(callError),
      );
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-2">
        <div role="status" className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted">AI check:</span>
          <StatusPill view={view} />
          {reasons.length ? <span>{reasons.join(" ")}</span> : null}
        </div>
        {closed || !checksOn ? null : (
          <Button
            variant="ghost"
            aria-label={`Check ${upload.filename} again`}
            loading={isLoading || waiting}
            onClick={() => void checkAgain()}
          >
            Check again
          </Button>
        )}
      </div>
      {gaveUp ? (
        <p role="status" className="text-xs text-muted">
          No new result yet.
          {check ? " The earlier one stays until it arrives." : ""}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}
