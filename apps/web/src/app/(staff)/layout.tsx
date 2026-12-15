import { StaffGate } from "@/components/staff/StaffGate";
import { StaffShell } from "@/components/staff/StaffShell";

/** Staff pages: signed in (StaffGate), inside the shell. */
export default function StaffLayout({ children }: LayoutProps<"/">) {
  return (
    <StaffGate>
      <StaffShell>{children}</StaffShell>
    </StaffGate>
  );
}
