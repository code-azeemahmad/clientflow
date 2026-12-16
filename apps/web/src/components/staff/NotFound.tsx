import Link from "next/link";

/** Shown for a missing or another practice's resource (the API answers 404 for both). */
export function NotFound({ what, back }: { what: string; back: string }) {
  return (
    <div className="flex flex-col items-start gap-3">
      <h1 className="text-2xl font-semibold">
        We couldn&apos;t find this {what}
      </h1>
      <p className="text-sm text-muted">
        It may have been removed, or the link is not complete.
      </p>
      <Link
        href={back}
        className="text-sm font-medium text-brand hover:underline"
      >
        Back
      </Link>
    </div>
  );
}
