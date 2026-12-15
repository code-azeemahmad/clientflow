import { baseApi as api } from "./baseApi";
export const addTagTypes = ["auth", "ops"] as const;
const injectedRtkApi = api
  .enhanceEndpoints({
    addTagTypes,
  })
  .injectEndpoints({
    endpoints: (build) => ({
      csrf: build.query<CsrfApiResponse, CsrfApiArg>({
        query: () => ({ url: `/api/v1/auth/csrf` }),
        providesTags: ["auth"],
      }),
      login: build.mutation<LoginApiResponse, LoginApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/auth/login`,
          method: "POST",
          body: queryArg.loginRequest,
        }),
        invalidatesTags: ["auth"],
      }),
      logout: build.mutation<LogoutApiResponse, LogoutApiArg>({
        query: () => ({ url: `/api/v1/auth/logout`, method: "POST" }),
        invalidatesTags: ["auth"],
      }),
      me: build.query<MeApiResponse, MeApiArg>({
        query: () => ({ url: `/api/v1/auth/me` }),
        providesTags: ["auth"],
      }),
      mfaEnroll: build.mutation<MfaEnrollApiResponse, MfaEnrollApiArg>({
        query: () => ({ url: `/api/v1/auth/mfa/enroll`, method: "POST" }),
        invalidatesTags: ["auth"],
      }),
      mfaRecover: build.mutation<MfaRecoverApiResponse, MfaRecoverApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/auth/mfa/recover`,
          method: "POST",
          body: queryArg.mfaCodeRequest,
        }),
        invalidatesTags: ["auth"],
      }),
      mfaVerify: build.mutation<MfaVerifyApiResponse, MfaVerifyApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/auth/mfa/verify`,
          method: "POST",
          body: queryArg.mfaCodeRequest,
        }),
        invalidatesTags: ["auth"],
      }),
      forgotPassword: build.mutation<
        ForgotPasswordApiResponse,
        ForgotPasswordApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/auth/password/forgot`,
          method: "POST",
          body: queryArg.forgotPasswordRequest,
        }),
        invalidatesTags: ["auth"],
      }),
      resetPassword: build.mutation<
        ResetPasswordApiResponse,
        ResetPasswordApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/auth/password/reset`,
          method: "POST",
          body: queryArg.resetPasswordRequest,
        }),
        invalidatesTags: ["auth"],
      }),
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
export type CsrfApiResponse = unknown;
export type CsrfApiArg = void;
export type LoginApiResponse =
  /** status 200 Successful Response */ LoginResponse;
export type LoginApiArg = {
  loginRequest: LoginRequestWrite;
};
export type LogoutApiResponse = unknown;
export type LogoutApiArg = void;
export type MeApiResponse = /** status 200 Successful Response */ MeResponse;
export type MeApiArg = void;
export type MfaEnrollApiResponse =
  /** status 200 Successful Response */ MfaEnrollResponse;
export type MfaEnrollApiArg = void;
export type MfaRecoverApiResponse = unknown;
export type MfaRecoverApiArg = {
  mfaCodeRequest: MfaCodeRequest;
};
export type MfaVerifyApiResponse =
  /** status 200 Successful Response */ MfaVerifyResponse;
export type MfaVerifyApiArg = {
  mfaCodeRequest: MfaCodeRequest;
};
export type ForgotPasswordApiResponse = unknown;
export type ForgotPasswordApiArg = {
  forgotPasswordRequest: ForgotPasswordRequest;
};
export type ResetPasswordApiResponse = unknown;
export type ResetPasswordApiArg = {
  resetPasswordRequest: ResetPasswordRequestWrite;
};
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
export type LoginResponse = {
  mfa_enrolled: boolean;
};
export type LoginRequest = {
  email: string;
};
export type LoginRequestWrite = {
  email: string;
  password: string;
};
export type MeFirm = {
  country: string;
  id: string;
  name: string;
  slug: string;
  timezone: string;
};
export type MeUsage = {
  active_clients: number;
  staff_users: number;
  storage_bytes: number;
};
export type MeUser = {
  email: string;
  full_name: string;
  id: string;
};
export type MeResponse = {
  firm: MeFirm;
  is_demo: boolean;
  plan: "trial" | "solo" | "practice" | "firm" | "demo";
  role: "owner" | "staff";
  usage: MeUsage;
  user: MeUser;
};
export type MfaEnrollResponse = {
  otpauth_uri: string;
  qr_svg: string;
};
export type MfaCodeRequest = {
  code: string;
};
export type MfaVerifyResponse = {
  recovery_codes: string[] | null;
};
export type ForgotPasswordRequest = {
  email: string;
};
export type ResetPasswordRequest = {
  token: string;
};
export type ResetPasswordRequestWrite = {
  new_password: string;
  token: string;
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
  useCsrfQuery,
  useLazyCsrfQuery,
  useLoginMutation,
  useLogoutMutation,
  useMeQuery,
  useLazyMeQuery,
  useMfaEnrollMutation,
  useMfaRecoverMutation,
  useMfaVerifyMutation,
  useForgotPasswordMutation,
  useResetPasswordMutation,
  useSignupMutation,
  useVerifyEmailMutation,
  useHealthzQuery,
  useLazyHealthzQuery,
} = injectedRtkApi;
