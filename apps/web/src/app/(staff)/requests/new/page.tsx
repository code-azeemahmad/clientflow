import type { Metadata } from "next";
import { Suspense } from "react";

import { RequestWizard } from "@/components/requests/wizard/RequestWizard";

export const metadata: Metadata = { title: "New request · ClientFlow" };

// The wizard reads `?client=` with useSearchParams, which needs a Suspense boundary.
export default function NewRequestPage() {
  return (
    <Suspense fallback={null}>
      <RequestWizard />
    </Suspense>
  );
}
