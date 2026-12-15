import Link from "next/link";
import type { ReactNode } from "react";

import { DropTokenFromUrl } from "./DropTokenFromUrl";

type MissingLinkProps = {
  title: string;
  /** Set when the URL may hold a (malformed) token: it is cleared from the address bar. */
  cleanPath?: string;
  children: ReactNode;
};

/** An email-link page opened without its token (or after a refresh, which drops it). */
export function MissingLink({ title, cleanPath, children }: MissingLinkProps) {
  return (
    <div className="flex flex-col gap-4">
      {cleanPath ? <DropTokenFromUrl cleanPath={cleanPath} /> : null}
      <h1 className="text-2xl font-semibold">{title}</h1>
      <p className="text-sm text-muted">{children}</p>
      <Link
        href="/login"
        className="text-sm text-brand underline-offset-2 hover:underline"
      >
        Go to sign in
      </Link>
    </div>
  );
}
