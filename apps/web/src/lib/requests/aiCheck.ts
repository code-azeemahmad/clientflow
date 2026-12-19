/** What an AI check found, in plain words for staff. Only fixed sentences, labels and dates. */
import type { AiCheckOut } from "@/lib/api/generated";
import { formatDay } from "@/lib/format";

type Reason = AiCheckOut["reason_codes"][number];

/** Each sentence once, in the API's order (the main problem first). */
export function aiReasons(
  check: AiCheckOut,
  expectedType: string | undefined,
  typeLabels: ReadonlyMap<string, string>,
): string[] {
  const sentences = check.reason_codes.map((code) =>
    sentence(code, check, expectedType, typeLabels),
  );
  return [...new Set(sentences)];
}

function sentence(
  code: Reason,
  check: AiCheckOut,
  expectedType: string | undefined,
  typeLabels: ReadonlyMap<string, string>,
): string {
  switch (code) {
    case "wrong_type":
      return wrongType(
        check.doc_type === "other"
          ? undefined
          : typeLabels.get(check.doc_type ?? ""),
        typeLabels.get(expectedType ?? ""),
      );
    case "wrong_period": {
      const start = check.period_start ?? check.period_end;
      const end = check.period_end ?? check.period_start;
      return start && end
        ? `Covers ${formatPeriod(start, end)}, not the period asked for.`
        : "Covers another period than the one asked for.";
    }
    case "name_mismatch":
      return "The name on it doesn't match the client.";
    case "period_unknown":
      return "No clear dates on it.";
    case "low_confidence":
      return check.confidence === null
        ? "The check isn't sure."
        : `The check is only ${Math.floor(check.confidence * 100)}% sure.`;
    case "unreadable":
      return "Too unclear to read.";
    case "password_protected":
      return "It needs a password to open.";
    case "demo_quota":
      return "This demo's automatic checks are used up.";
    case "invalid_output":
    case "provider_unavailable":
    case "provider_refused":
    case "check_failed":
      return "The check didn't work this time.";
  }
}

function wrongType(seen: string | undefined, asked: string | undefined) {
  if (seen && asked) return `Looks like “${seen}”, not “${asked}”.`;
  if (asked) return `Doesn't look like “${asked}”.`;
  return "Doesn't look like the document asked for.";
}

export function formatPeriod(start: string, end: string): string {
  return start === end
    ? formatDay(start)
    : `${formatDay(start)} to ${formatDay(end)}`;
}
