import type { ComponentProps, ReactNode } from "react";

import { Alert } from "@/components/ui/Alert";
import { InlineConfirm } from "@/components/ui/InlineConfirm";

/** A titled section with a button that asks "Are you sure?" inline before acting. */
export function ConfirmAction({
  id,
  title,
  description,
  error,
  ...confirm
}: {
  id: string;
  title: string;
  description: ReactNode;
  error?: string;
} & ComponentProps<typeof InlineConfirm>) {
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
      <InlineConfirm {...confirm} />
    </section>
  );
}
