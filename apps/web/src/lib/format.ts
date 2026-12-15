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
