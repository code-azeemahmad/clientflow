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

/**
 * Request and item writes change the client workspace (progress, open requests) and the
 * dashboard counts; the API drops its cached summary on the same writes. Creating, cancelling
 * and archiving a client (which may cancel) also move the active-client usage in `/auth/me`.
 */
const REQUEST_WRITE = ["requests", "clients", "dashboard"] as const;
const ACTIVE_CLIENTS_CHANGE = [...REQUEST_WRITE, "auth"] as const;

api.enhanceEndpoints({
  endpoints: {
    // A new time zone moves "today": overdue flags and dashboard counts change.
    updateFirmSettings: {
      invalidatesTags: [...FIRM_AND_AUTH, ...REQUEST_WRITE],
    },
    // A request for a client with none open makes that client active (`/auth/me` usage).
    createRequest: { invalidatesTags: [...ACTIVE_CLIENTS_CHANGE] },
    updateRequest: { invalidatesTags: [...REQUEST_WRITE] },
    cancelRequest: { invalidatesTags: [...ACTIVE_CLIENTS_CHANGE] },
    addItem: { invalidatesTags: [...REQUEST_WRITE] },
    updateItem: { invalidatesTags: [...REQUEST_WRITE] },
    deleteItem: { invalidatesTags: [...REQUEST_WRITE] },
    // Sending makes the client active (`/auth/me` usage).
    sendRequest: { invalidatesTags: [...ACTIVE_CLIENTS_CHANGE] },
    // The new link's email joins the request's timeline.
    rotatePortalLink: { invalidatesTags: ["requests"] },
    // Filing or deleting a file can change its item's status.
    moveUpload: { invalidatesTags: [...REQUEST_WRITE] },
    deleteRequestUpload: { invalidatesTags: [...REQUEST_WRITE] },
    // Its decisions are item writes; a check's result comes later (useAiWait asks for it).
    getReviewQueue: { providesTags: ["requests", "uploads"] },
    revalidateUpload: { invalidatesTags: [] },
    // One-off URLs: each call is audited, so never refetched by a tag and never kept.
    getDownloadUrl: { providesTags: [], keepUnusedDataFor: 0 },
    getPreviewUrl: { providesTags: [], keepUnusedDataFor: 0 },
    // A preview opens another request in the portal pages: drop the one cached before.
    previewPortal: { invalidatesTags: ["portal"] },
    // Signing out replaces the page; refetching would only get a 401.
    portalLogout: { invalidatesTags: [] },
    // A renamed client shows in request lists too.
    updateClient: { invalidatesTags: ["clients", "requests"] },
    archiveClient: { invalidatesTags: [...ACTIVE_CLIENTS_CHANGE] },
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
