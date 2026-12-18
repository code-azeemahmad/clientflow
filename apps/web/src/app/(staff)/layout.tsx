import { StaffGate } from "@/components/staff/StaffGate";
import { StaffShell } from "@/components/staff/StaffShell";

/** Rendered per request so the `no-store` header from next.config.ts survives (STAFF_PAGES). */
export const dynamic = "force-dynamic";

/** Staff pages: signed in (StaffGate), inside the shell. */
export default function StaffLayout({ children }: LayoutProps<"/">) {
  return (
    <StaffGate>
      <StaffShell>{children}</StaffShell>
    </StaffGate>
  );
}
