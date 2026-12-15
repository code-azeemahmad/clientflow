/**
 * Redux store factory. App Router renders on the server for every request, so build one store
 * per request/browser session with `makeStore()` (never a module-level singleton, which would be
 * shared between users on the server). `app/StoreProvider.tsx` holds it.
 */
import { configureStore } from "@reduxjs/toolkit";
import { setupListeners } from "@reduxjs/toolkit/query";
import { useDispatch, useSelector } from "react-redux";

import { api } from "@/lib/api/generated";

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
