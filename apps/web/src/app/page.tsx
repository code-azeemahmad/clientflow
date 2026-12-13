// Placeholder landing page; the marketing page is built in a later phase.
export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center gap-6 px-6 py-24">
      <h1 className="text-3xl font-semibold tracking-tight">ClientFlow</h1>
      <p className="max-w-[70ch] text-lg text-muted">
        Send clients a document checklist. They upload from any device, every
        file is checked, and reminders chase until everything arrives.
      </p>
    </main>
  );
}
