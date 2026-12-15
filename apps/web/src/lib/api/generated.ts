import { baseApi as api } from "./baseApi";
export const addTagTypes = ["auth", "ops"] as const;
const injectedRtkApi = api
  .enhanceEndpoints({
    addTagTypes,
  })
  .injectEndpoints({
    endpoints: (build) => ({
      signup: build.mutation<SignupApiResponse, SignupApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/auth/signup`,
          method: "POST",
          body: queryArg.signupRequest,
        }),
        invalidatesTags: ["auth"],
      }),
      verifyEmail: build.mutation<VerifyEmailApiResponse, VerifyEmailApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/auth/verify-email`,
          method: "POST",
          body: queryArg.verifyEmailRequest,
        }),
        invalidatesTags: ["auth"],
      }),
      healthz: build.query<HealthzApiResponse, HealthzApiArg>({
        query: () => ({ url: `/api/v1/healthz` }),
        providesTags: ["ops"],
      }),
    }),
    overrideExisting: false,
  });
export { injectedRtkApi as api };
export type SignupApiResponse = unknown;
export type SignupApiArg = {
  signupRequest: SignupRequestWrite;
};
export type VerifyEmailApiResponse = unknown;
export type VerifyEmailApiArg = {
  verifyEmailRequest: VerifyEmailRequestWrite;
};
export type HealthzApiResponse =
  /** status 200 Successful Response */ HealthResponse;
export type HealthzApiArg = void;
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
export type SignupRequest = {
  country: string;
  email: string;
  firm_name: string;
  full_name: string;
  timezone: string;
};
export type SignupRequestWrite = {
  country: string;
  email: string;
  firm_name: string;
  full_name: string;
  password: string;
  timezone: string;
};
export type VerifyEmailRequest = {
  token: string;
};
export type VerifyEmailRequestWrite = {
  password: string;
  token: string;
};
export type HealthResponse = {
  status: "ok";
};
export const {
  useSignupMutation,
  useVerifyEmailMutation,
  useHealthzQuery,
  useLazyHealthzQuery,
} = injectedRtkApi;
