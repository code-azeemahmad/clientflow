"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";

/**
 * A titled section with a button that asks "Are you sure?" inline before acting. Focus moves to
 * the confirm button when asked, and back to the trigger on "keep".
 */
export function ConfirmAction({
  id,
  title,
  description,
  trigger,
  question,
  confirm,
  keep = "Keep",
  busy,
  error,
  onConfirm,
}: {
  id: string;
  title: string;
  description: ReactNode;
  trigger: string;
  question: string;
  confirm: string;
  keep?: string;
  busy: boolean;
  error?: string;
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

  return (
    <section
      aria-labelledby={`${id}-heading`}
      className="flex flex-col gap-3 border-t border-border pt-6"
    >
      <h2 id={`${id}-heading`} className="text-lg font-semibold">
        {title}
      </h2>
      <p className="text-sm text-muted">{description}</p>
      {error ? <Alert tone="danger">{error}</Alert> : null}
      {asking ? (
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
      ) : (
        <div>
          <Button
            ref={triggerRef}
            variant="secondary"
            onClick={() => setAsking(true)}
          >
            {trigger}
          </Button>
        </div>
      )}
    </section>
  );
}
