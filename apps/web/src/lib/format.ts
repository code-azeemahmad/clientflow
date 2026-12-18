/** Day-month-year, as the UK accounting practices this is built for write dates. */
const DATE_LOCALE = "en-GB";

/** "15 Dec 2026" in the firm's time zone. Client-side only (dates come from API queries). */
export function formatDate(iso: string, timeZone?: string): string {
  return new Intl.DateTimeFormat(DATE_LOCALE, {
    dateStyle: "medium",
    timeZone,
  }).format(new Date(iso));
}

/** Every IANA zone the browser knows, plus `current` if it is missing from that list. */
export function timeZones(current?: string): string[] {
  const zones = Intl.supportedValuesOf("timeZone");
  return current && !zones.includes(current) ? [current, ...zones] : zones;
}

/** "14 Apr 2026" for a date-only value ("2026-04-14"), which has no time zone of its own. */
export function formatDay(isoDate: string): string {
  return new Intl.DateTimeFormat(DATE_LOCALE, {
    dateStyle: "medium",
    timeZone: "UTC",
  }).format(new Date(`${isoDate}T00:00:00Z`));
}

/** Today as "YYYY-MM-DD" in `timeZone` (the firm's: due dates and "overdue" use it). */
export function todayIn(timeZone: string, now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  const part = (type: string) => parts.find((p) => p.type === type)?.value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}

/** `isoDate` plus `days` (calendar arithmetic in UTC, so no daylight-saving drift). */
export function addDays(isoDate: string, days: number): string {
  const date = new Date(`${isoDate}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

const KB = 1024;

/** "820 KB", "3.4 MB". */
export function formatSize(bytes: number): string {
  if (bytes < KB) return `${bytes} B`;
  if (bytes < KB * KB) return `${Math.round(bytes / KB)} KB`;
  return `${(bytes / (KB * KB)).toFixed(1)} MB`;
}
