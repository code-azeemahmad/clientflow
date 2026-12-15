"use client";

import { useCallback } from "react";

import { CSRF_COOKIE, readCookie } from "@/lib/api/baseApi";
import { api } from "@/lib/api/generated";
import { useAppDispatch } from "@/store";

/**
 * Every POST needs the `cf_csrf` cookie (double submit, docs/security.md §5). A visitor who has
 * not signed in yet may not have one: fetch it just before the first submit, never on load.
 * A one-off request with no cache subscription: the auth mutations invalidate the `auth` tag,
 * and a subscribed query would be fetched again after every sign-in step.
 */
export function useEnsureCsrf(): () => Promise<void> {
  const dispatch = useAppDispatch();
  return useCallback(async () => {
    if (readCookie(CSRF_COOKIE, document.cookie)) return;
    await dispatch(
      api.endpoints.csrf.initiate(undefined, {
        subscribe: false,
        forceRefetch: true,
      }),
    ).unwrap();
  }, [dispatch]);
}
