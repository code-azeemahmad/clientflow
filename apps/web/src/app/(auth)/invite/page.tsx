import type { Metadata } from "next";

import { MissingLink } from "@/components/auth/MissingLink";

export const metadata: Metadata = {
  title: "Accept your invitation · ClientFlow",
};

/** Where an invitation page lands after a refresh: the token was taken out of the URL. */
export default function InviteWithoutTokenPage() {
  return (
    <MissingLink title="Open the link from your email">
      For your security the link is removed from the address bar once the page
      opens. Open the invitation email again to continue.
    </MissingLink>
  );
}
