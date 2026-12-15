/**
 * Countries offered at sign-up. Names are written out rather than taken from
 * `Intl.DisplayNames`, whose output differs between Node's and the browser's ICU data and would
 * break hydration. Any ISO 3166-1 alpha-2 code is valid for the API; extend as needed.
 */
export const COUNTRIES = [
  { value: "AU", label: "Australia" },
  { value: "CA", label: "Canada" },
  { value: "FR", label: "France" },
  { value: "DE", label: "Germany" },
  { value: "IN", label: "India" },
  { value: "IE", label: "Ireland" },
  { value: "NL", label: "Netherlands" },
  { value: "NZ", label: "New Zealand" },
  { value: "PK", label: "Pakistan" },
  { value: "SG", label: "Singapore" },
  { value: "ZA", label: "South Africa" },
  { value: "ES", label: "Spain" },
  { value: "AE", label: "United Arab Emirates" },
  { value: "GB", label: "United Kingdom" },
  { value: "US", label: "United States" },
] as const;

const CODES: ReadonlySet<string> = new Set(
  COUNTRIES.map((country) => country.value),
);

/** The visitor's country from their browser language ("en-GB" -> "GB"), if offered. */
export function guessCountry(languages: readonly string[]): string | undefined {
  for (const tag of languages) {
    try {
      const region = new Intl.Locale(tag).maximize().region;
      if (region && CODES.has(region)) return region;
    } catch {
      continue; // malformed tag
    }
  }
  return undefined;
}
