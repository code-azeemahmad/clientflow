/**
 * Redux store factory. App Router renders on the server for every request, so build one store
 * per request/browser session with `makeStore()` (never a module-level singleton, which would be
 * shared between users on the server). `app/StoreProvider.tsx` holds it.
 */
import { configureStore } from "@reduxjs/toolkit";
import { setupListeners } from "@reduxjs/toolkit/query";
import { useDispatch, useSelector } from "react-redux";

import { api } from "@/lib/api/generated";

/**
 * Firm changes that move seat usage or the firm shown in the shell also refresh `/auth/me`
 * (tag "auth"). Kept here, not in each component, because the generated slice is not edited
 * by hand. `removeMember` is left out: removing yourself ends the session, and a refetch of
 * `/auth/me` would race the "signed out" redirect, so MembersPanel refreshes it only for others.
 */
const FIRM_AND_AUTH = ["firm", "auth"] as const;
api.enhanceEndpoints({
  endpoints: {
    updateFirmSettings: { invalidatesTags: [...FIRM_AND_AUTH] },
    inviteMember: { invalidatesTags: [...FIRM_AND_AUTH] },
    cancelInvite: { invalidatesTags: [...FIRM_AND_AUTH] },
    // Sign-out ends in a full page load. Refetching /auth/me first would get a 401, and the
    // staff gate's "session expired" redirect would race the "signed out" one.
    logout: { invalidatesTags: [] },
    // A new sign-in must never see firm data cached for whoever used this tab before.
    login: { invalidatesTags: [...FIRM_AND_AUTH] },
    mfaVerify: { invalidatesTags: [...FIRM_AND_AUTH] },
    mfaRecover: { invalidatesTags: [...FIRM_AND_AUTH] },
  },
});

export function makeStore() {
  const store = configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    // Mutation arguments (passwords, email-link tokens, codes) sit in the store briefly.
    devTools: process.env.NODE_ENV !== "production",
    middleware: (getDefaultMiddleware) =>
      getDefaultMiddleware().concat(api.middleware),
  });
  // refetchOnFocus / refetchOnReconnect support; harmless on the server.
  setupListeners(store.dispatch);
  return store;
}

export type AppStore = ReturnType<typeof makeStore>;
export type RootState = ReturnType<AppStore["getState"]>;
export type AppDispatch = AppStore["dispatch"];

export const useAppDispatch = useDispatch.withTypes<AppDispatch>();
export const useAppSelector = useSelector.withTypes<RootState>();
