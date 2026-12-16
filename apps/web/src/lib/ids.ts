const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Ids in the URL are UUIDs: anything else cannot exist, so don't ask the API. */
export function isUuid(value: string): boolean {
  return UUID_PATTERN.test(value);
}
