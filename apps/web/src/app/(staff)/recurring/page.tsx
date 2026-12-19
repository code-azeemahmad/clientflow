import type { Metadata } from "next";

import { RecurringList } from "@/components/recurring/RecurringList";

export const metadata: Metadata = {
  title: "Recurring requests · ClientFlow",
};

export default function RecurringPage() {
  return <RecurringList />;
}
