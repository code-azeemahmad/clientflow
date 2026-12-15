import { StaffGate } from "@/components/staff/StaffGate";

/** Staff pages. The shell (sidebar, top bar, user menu) arrives with the settings pages. */
export default function StaffLayout({ children }: LayoutProps<"/">) {
  return (
    <StaffGate>
      <main className="mx-auto w-full max-w-[1280px] flex-1 p-6">
        {children}
      </main>
    </StaffGate>
  );
}
