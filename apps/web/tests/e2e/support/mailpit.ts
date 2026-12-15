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

/** The link in the newest email to `to` whose path matches `path`, waiting for it to arrive. */
export async function linkFromEmail(to: string, path: RegExp): Promise<string> {
  let link: string | undefined;
  await expect
    .poll(
      async () => {
        const { messages } = await getJson<{ messages: Summary[] }>(
          `${MAILPIT_URL}/api/v1/search?query=${encodeURIComponent(`to:${to}`)}`,
        );
        for (const message of messages) {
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
      { message: `an email to ${to} with a ${path} link`, timeout: 30_000 },
    )
    .toBe(true);
  return link as string;
}
