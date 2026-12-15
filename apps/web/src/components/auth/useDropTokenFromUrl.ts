"use client";

import { useEffect } from "react";

/**
 * Email links carry a single-use token. Once the page has it, take it out of the address bar
 * and history so it is not left in the URL to be copied, synced or shown over a shoulder.
 * `replaceState` does not navigate: the token stays in the component's props. It rewrites the
 * session history entry only; the browser's global history keeps the visit (tokens are single
 * use and short-lived). A later server re-render of this route (router.refresh) would see the
 * clean URL and lose the token, so these pages never refresh themselves.
 */
export function useDropTokenFromUrl(cleanPath: string): void {
  useEffect(() => {
    window.history.replaceState(null, "", cleanPath);
  }, [cleanPath]);
}
