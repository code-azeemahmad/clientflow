/** Reads the emails the local stack sent (Mailpit API, docs/testing.md). */
import { expect } from "@playwright/test";

const MAILPIT_URL = process.env.MAILPIT_URL ?? "http://localhost:8025";

type Summary = { ID: string; Subject: string };

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(
      `Mailpit answered ${response.status}: is it on ${MAILPIT_URL}?`,
    );
  }
  return (await response.json()) as T;
}

/** A client's private link. */
export const PORTAL_LINK = /^\/p\/[A-Za-z0-9_-]{43}$/;

type Email = { subject?: RegExp; timeout?: number };

/** The link in the newest email to `to` (about `subject`) whose path matches `path`, waiting for
 * it to arrive. */
export async function linkFromEmail(
  to: string,
  path: RegExp,
  { subject = /./, timeout = 30_000 }: Email = {},
): Promise<string> {
  let link: string | undefined;
  await expect
    .poll(
      async () => {
        const { messages } = await getJson<{ messages: Summary[] }>(
          `${MAILPIT_URL}/api/v1/search?query=${encodeURIComponent(`to:${to}`)}`,
        );
        for (const message of messages) {
          if (!subject.test(message.Subject)) continue;
          const { Text } = await getJson<{ Text: string }>(
            `${MAILPIT_URL}/api/v1/message/${message.ID}`,
          );
          link = Text.match(/https?:\/\/\S+/g)?.find((url) =>
            path.test(new URL(url).pathname),
          );
          if (link) return true;
        }
        return false;
      },
      { message: `an email to ${to} with a ${path} link`, timeout },
    )
    .toBe(true);
  return link as string;
}
