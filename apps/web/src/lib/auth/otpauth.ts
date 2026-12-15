/** The base32 secret in an `otpauth://` URI, grouped in fours for typing by hand. */
export function manualEntryKey(otpauthUri: string): string | undefined {
  try {
    const secret = new URL(otpauthUri).searchParams.get("secret");
    return secret ? (secret.match(/.{1,4}/g) ?? []).join(" ") : undefined;
  } catch {
    return undefined;
  }
}
