"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/Button";

/**
 * A button that asks "Are you sure?" inline before acting. Focus moves to the confirm button
 * when asked, and back to the trigger on "keep".
 */
export function InlineConfirm({
  trigger,
  triggerLabel,
  question,
  confirm,
  keep = "Keep",
  busy,
  onConfirm,
}: {
  trigger: string;
  triggerLabel?: string; // for screen readers, where several rows have the same button
  question: string;
  confirm: string;
  keep?: string;
  busy: boolean;
  onConfirm: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef(false);

  useEffect(() => {
    if (asking || !returnFocus.current) return;
    returnFocus.current = false;
    triggerRef.current?.focus();
  }, [asking]);

  if (!asking) {
    return (
      <div>
        <Button
          ref={triggerRef}
          variant="secondary"
          aria-label={triggerLabel}
          onClick={() => setAsking(true)}
        >
          {trigger}
        </Button>
      </div>
    );
  }
  return (
    <div
      className="flex flex-wrap items-center gap-2"
      role="group"
      aria-label={question}
    >
      <span className="text-sm">{question}</span>
      <Button variant="danger" loading={busy} autoFocus onClick={onConfirm}>
        {confirm}
      </Button>
      <Button
        variant="ghost"
        onClick={() => {
          returnFocus.current = true;
          setAsking(false);
        }}
      >
        {keep}
      </Button>
    </div>
  );
}
