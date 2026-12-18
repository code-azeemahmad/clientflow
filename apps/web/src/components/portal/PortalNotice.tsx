import { PageHeading } from "@/components/ui/PageHeading";

const NOTICES = {
  bad_link: {
    title: "This link doesn't work any more",
    body: "It may have been replaced by a newer one, or copied without its last part. Open the most recent link you were sent, or ask your accountant for a new one.",
  },
  expired: {
    title: "Please open your link again",
    body: "For your security this page closes after a while. Open the link your accountant sent you to carry on: everything you have sent is saved.",
  },
  signed_out: {
    title: "You're signed out",
    body: "Everything you have sent is saved, and your link still works when you want to come back. On a shared computer, clear the browser history too, so nobody else can open it from there.",
  },
} as const;

/** A portal page with nothing else to show. Never says which of the reasons it was. */
export function PortalNotice({ kind }: { kind: keyof typeof NOTICES }) {
  const { title, body } = NOTICES[kind];
  return (
    <div className="flex flex-col gap-4 rounded-card border border-border bg-surface p-6 shadow-card">
      <PageHeading focus>{title}</PageHeading>
      <p className="text-muted">{body}</p>
    </div>
  );
}
