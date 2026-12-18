/**
 * The bell's number. `GET /notifications` sends it in the `X-Unread-Count` header, which the
 * generated endpoint drops, so this small query reads only that (one row, polled).
 */
import { api } from "@/lib/api/generated";

const UNREAD_HEADER = "X-Unread-Count";

const unreadApi = api.injectEndpoints({
  endpoints: (build) => ({
    unreadCount: build.query<number, undefined>({
      query: () => ({
        url: "/api/v1/notifications",
        params: { unread: true, limit: 1 },
      }),
      transformResponse: (_page: unknown, meta) => {
        const count = Number(meta?.response?.headers.get(UNREAD_HEADER));
        return Number.isSafeInteger(count) && count > 0 ? count : 0;
      },
      providesTags: ["notifications"],
    }),
  }),
  overrideExisting: false,
});

export const { useUnreadCountQuery } = unreadApi;
