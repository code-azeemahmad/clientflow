import { baseApi as api } from "./baseApi";
export const addTagTypes = ["ops"] as const;
const injectedRtkApi = api
  .enhanceEndpoints({
    addTagTypes,
  })
  .injectEndpoints({
    endpoints: (build) => ({
      healthz: build.query<HealthzApiResponse, HealthzApiArg>({
        query: () => ({ url: `/api/v1/healthz` }),
        providesTags: ["ops"],
      }),
    }),
    overrideExisting: false,
  });
export { injectedRtkApi as api };
export type HealthzApiResponse =
  /** status 200 Successful Response */ HealthResponse;
export type HealthzApiArg = void;
export type HealthResponse = {
  status: "ok";
};
export type FieldError = {
  code: string;
  field: string;
  message: string;
};
export type Problem = {
  code: string;
  detail: string;
  errors?: FieldError[] | null;
  limit?: number | null;
  request_id: string;
  status: number;
  title: string;
  type: string;
};
export const { useHealthzQuery, useLazyHealthzQuery } = injectedRtkApi;
