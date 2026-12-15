import Link from "next/link";

/** Auth pages: one 400 px card (docs/design.md §6). */
export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <main className="flex flex-1 flex-col items-center justify-center px-4 py-12">
      <Link
        href="/"
        className="mb-6 text-xl font-semibold tracking-tight text-ink"
      >
        ClientFlow
      </Link>
      <div className="w-full max-w-[400px] rounded-card border border-border bg-surface p-6 shadow-card sm:p-8">
        {children}
      </div>
    </main>
  );
}
