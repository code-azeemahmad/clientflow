import type { Metadata } from "next";

/** Rendered per request so the `no-store` header from next.config.ts survives (TOKEN_PAGES). */
export const dynamic = "force-dynamic";

// A private link: never in a search index, whoever posts it where.
export const metadata: Metadata = {
  title: "Your documents · ClientFlow",
  robots: { index: false, follow: false },
};

/** Client portal: one column, 16 px text (docs/design.md §4). */
export default function PortalLayout({ children }: LayoutProps<"/p">) {
  return (
    <main className="mx-auto flex w-full max-w-[560px] flex-1 flex-col px-4 py-6 text-base sm:py-10">
      {children}
    </main>
  );
}
