/**
 * An email's HTML as text: the generated endpoint would parse it as JSON. Errors are still JSON.
 * The HTML is only ever shown inside a sandboxed iframe (docs/security.md).
 */
import { api } from "@/lib/api/generated";

const previewApi = api.injectEndpoints({
  endpoints: (build) => ({
    emailHtml: build.query<string, string>({
      query: (messageId) => ({
        url: `/api/v1/outbox/${messageId}/preview`,
        responseHandler: (response) =>
          response.ok ? response.text() : response.json(),
      }),
      keepUnusedDataFor: 0, // an email not sent yet can still change
    }),
  }),
  overrideExisting: false,
});

export const { useEmailHtmlQuery } = previewApi;
