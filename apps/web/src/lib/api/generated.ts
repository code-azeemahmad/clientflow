import { baseApi as api } from "./baseApi";
export const addTagTypes = ["auth", "templates", "firm", "ops"] as const;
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
      acceptInvite: build.mutation<AcceptInviteApiResponse, AcceptInviteApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/auth/invites/accept`,
            method: "POST",
            body: queryArg.acceptInviteRequest,
          }),
          invalidatesTags: ["auth"],
        },
      ),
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
      listDocTypes: build.query<ListDocTypesApiResponse, ListDocTypesApiArg>({
        query: () => ({ url: `/api/v1/doc-types` }),
        providesTags: ["templates"],
      }),
      getFirmSettings: build.query<
        GetFirmSettingsApiResponse,
        GetFirmSettingsApiArg
      >({
        query: () => ({ url: `/api/v1/firm` }),
        providesTags: ["firm"],
      }),
      updateFirmSettings: build.mutation<
        UpdateFirmSettingsApiResponse,
        UpdateFirmSettingsApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/firm`,
          method: "PATCH",
          body: queryArg.firmSettingsUpdate,
        }),
        invalidatesTags: ["firm"],
      }),
      listInvites: build.query<ListInvitesApiResponse, ListInvitesApiArg>({
        query: () => ({ url: `/api/v1/firm/invites` }),
        providesTags: ["firm"],
      }),
      inviteMember: build.mutation<InviteMemberApiResponse, InviteMemberApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/firm/invites`,
            method: "POST",
            body: queryArg.inviteRequest,
          }),
          invalidatesTags: ["firm"],
        },
      ),
      cancelInvite: build.mutation<CancelInviteApiResponse, CancelInviteApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/firm/invites/${queryArg.inviteId}`,
            method: "DELETE",
          }),
          invalidatesTags: ["firm"],
        },
      ),
      listMembers: build.query<ListMembersApiResponse, ListMembersApiArg>({
        query: () => ({ url: `/api/v1/firm/members` }),
        providesTags: ["firm"],
      }),
      removeMember: build.mutation<RemoveMemberApiResponse, RemoveMemberApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/firm/members/${queryArg.userId}`,
            method: "DELETE",
          }),
          invalidatesTags: ["firm"],
        },
      ),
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
export type AcceptInviteApiResponse = unknown;
export type AcceptInviteApiArg = {
  acceptInviteRequest: AcceptInviteRequestWrite;
};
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
export type ListDocTypesApiResponse =
  /** status 200 Successful Response */ DocTypeList;
export type ListDocTypesApiArg = void;
export type GetFirmSettingsApiResponse =
  /** status 200 Successful Response */ FirmSettings;
export type GetFirmSettingsApiArg = void;
export type UpdateFirmSettingsApiResponse =
  /** status 200 Successful Response */ FirmSettings;
export type UpdateFirmSettingsApiArg = {
  firmSettingsUpdate: FirmSettingsUpdate;
};
export type ListInvitesApiResponse =
  /** status 200 Successful Response */ InviteList;
export type ListInvitesApiArg = void;
export type InviteMemberApiResponse =
  /** status 201 Successful Response */ InviteResponse;
export type InviteMemberApiArg = {
  inviteRequest: InviteRequest;
};
export type CancelInviteApiResponse = unknown;
export type CancelInviteApiArg = {
  inviteId: string;
};
export type ListMembersApiResponse =
  /** status 200 Successful Response */ MemberList;
export type ListMembersApiArg = void;
export type RemoveMemberApiResponse = unknown;
export type RemoveMemberApiArg = {
  userId: string;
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
export type AcceptInviteRequest = {
  full_name: string;
  token: string;
};
export type AcceptInviteRequestWrite = {
  full_name: string;
  password: string;
  token: string;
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
export type DocTypeOut = {
  code: string;
  country: string | null;
  label: string;
};
export type DocTypeList = {
  items: DocTypeOut[];
};
export type FirmSettings = {
  ai_confidence_threshold: string;
  ai_enabled: boolean;
  country: string;
  id: string;
  is_demo: boolean;
  name: string;
  plan_code: "trial" | "solo" | "practice" | "firm" | "demo";
  retention_months: number;
  slug: string;
  timezone: string;
  trial_ends_at: string | null;
};
export type FirmSettingsUpdate = {
  ai_confidence_threshold?: number | string | null;
  ai_enabled?: boolean | null;
  name?: string | null;
  retention_months?: number | null;
  timezone?: string | null;
};
export type Invite = {
  created_at: string;
  email: string;
  expires_at: string;
  id: string;
  invited_by_name: string | null;
  role: "owner" | "staff";
};
export type InviteList = {
  items: Invite[];
};
export type InviteResponse = {
  email: string;
  expires_at: string;
  role: "owner" | "staff";
};
export type InviteRequest = {
  email: string;
  role: "owner" | "staff";
};
export type Member = {
  email: string;
  full_name: string;
  role: "owner" | "staff";
  user_id: string;
};
export type MemberList = {
  items: Member[];
};
export type HealthResponse = {
  status: "ok";
};
export const {
  useCsrfQuery,
  useLazyCsrfQuery,
  useAcceptInviteMutation,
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
  useListDocTypesQuery,
  useLazyListDocTypesQuery,
  useGetFirmSettingsQuery,
  useLazyGetFirmSettingsQuery,
  useUpdateFirmSettingsMutation,
  useListInvitesQuery,
  useLazyListInvitesQuery,
  useInviteMemberMutation,
  useCancelInviteMutation,
  useListMembersQuery,
  useLazyListMembersQuery,
  useRemoveMemberMutation,
  useHealthzQuery,
  useLazyHealthzQuery,
} = injectedRtkApi;
