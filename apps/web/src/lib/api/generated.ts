import { baseApi as api } from "./baseApi";
export const addTagTypes = [
  "auth",
  "clients",
  "dashboard",
  "templates",
  "firm",
  "ops",
  "notifications",
  "outbox",
  "portal",
  "requests",
  "uploads",
] as const;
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
      listClients: build.query<ListClientsApiResponse, ListClientsApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/clients`,
          params: {
            q: queryArg.q,
            archived: queryArg.archived,
            limit: queryArg.limit,
            cursor: queryArg.cursor,
          },
        }),
        providesTags: ["clients"],
      }),
      createClient: build.mutation<CreateClientApiResponse, CreateClientApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/clients`,
            method: "POST",
            body: queryArg.clientCreate,
          }),
          invalidatesTags: ["clients"],
        },
      ),
      getClient: build.query<GetClientApiResponse, GetClientApiArg>({
        query: (queryArg) => ({ url: `/api/v1/clients/${queryArg.clientId}` }),
        providesTags: ["clients"],
      }),
      updateClient: build.mutation<UpdateClientApiResponse, UpdateClientApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/clients/${queryArg.clientId}`,
            method: "PATCH",
            body: queryArg.clientUpdate,
          }),
          invalidatesTags: ["clients"],
        },
      ),
      archiveClient: build.mutation<
        ArchiveClientApiResponse,
        ArchiveClientApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/clients/${queryArg.clientId}/archive`,
          method: "POST",
          body: queryArg.body,
        }),
        invalidatesTags: ["clients"],
      }),
      getSummary: build.query<GetSummaryApiResponse, GetSummaryApiArg>({
        query: () => ({ url: `/api/v1/dashboard/summary` }),
        providesTags: ["dashboard"],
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
      listNotifications: build.query<
        ListNotificationsApiResponse,
        ListNotificationsApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/notifications`,
          params: {
            unread: queryArg.unread,
            limit: queryArg.limit,
            cursor: queryArg.cursor,
          },
        }),
        providesTags: ["notifications"],
      }),
      markRead: build.mutation<MarkReadApiResponse, MarkReadApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/notifications/read`,
          method: "POST",
          body: queryArg.markRead,
        }),
        invalidatesTags: ["notifications"],
      }),
      listOutbox: build.query<ListOutboxApiResponse, ListOutboxApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/outbox`,
          params: {
            status: queryArg.status,
            limit: queryArg.limit,
            cursor: queryArg.cursor,
          },
        }),
        providesTags: ["outbox"],
      }),
      previewEmail: build.query<PreviewEmailApiResponse, PreviewEmailApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/outbox/${queryArg.messageId}/preview`,
        }),
        providesTags: ["outbox"],
      }),
      proposeNotApplicable: build.mutation<
        ProposeNotApplicableApiResponse,
        ProposeNotApplicableApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/portal/items/${queryArg.itemId}/not-applicable`,
          method: "POST",
          body: queryArg.notApplicableIn,
        }),
        invalidatesTags: ["portal"],
      }),
      portalLogout: build.mutation<PortalLogoutApiResponse, PortalLogoutApiArg>(
        {
          query: () => ({ url: `/api/v1/portal/logout`, method: "POST" }),
          invalidatesTags: ["portal"],
        },
      ),
      getPortalRequest: build.query<
        GetPortalRequestApiResponse,
        GetPortalRequestApiArg
      >({
        query: () => ({ url: `/api/v1/portal/request` }),
        providesTags: ["portal"],
      }),
      startPortalSession: build.mutation<
        StartPortalSessionApiResponse,
        StartPortalSessionApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/portal/session`,
          method: "POST",
          body: queryArg.sessionStart,
        }),
        invalidatesTags: ["portal"],
      }),
      createUpload: build.mutation<CreateUploadApiResponse, CreateUploadApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/portal/uploads`,
            method: "POST",
            body: queryArg.uploadCreate,
          }),
          invalidatesTags: ["portal"],
        },
      ),
      deleteUpload: build.mutation<DeleteUploadApiResponse, DeleteUploadApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/portal/uploads/${queryArg.uploadId}`,
            method: "DELETE",
          }),
          invalidatesTags: ["portal"],
        },
      ),
      completeUpload: build.mutation<
        CompleteUploadApiResponse,
        CompleteUploadApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/portal/uploads/${queryArg.uploadId}/complete`,
          method: "POST",
        }),
        invalidatesTags: ["portal"],
      }),
      listRequests: build.query<ListRequestsApiResponse, ListRequestsApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/requests`,
          params: {
            status: queryArg.status,
            client_id: queryArg.clientId,
            due_before: queryArg.dueBefore,
            assigned_to: queryArg.assignedTo,
            limit: queryArg.limit,
            cursor: queryArg.cursor,
          },
        }),
        providesTags: ["requests"],
      }),
      createRequest: build.mutation<
        CreateRequestApiResponse,
        CreateRequestApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/requests`,
          method: "POST",
          body: queryArg.requestCreate,
        }),
        invalidatesTags: ["requests"],
      }),
      listRecurring: build.query<ListRecurringApiResponse, ListRecurringApiArg>(
        {
          query: () => ({ url: `/api/v1/requests/recurring` }),
          providesTags: ["requests"],
        },
      ),
      getRequest: build.query<GetRequestApiResponse, GetRequestApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}`,
        }),
        providesTags: ["requests"],
      }),
      updateRequest: build.mutation<
        UpdateRequestApiResponse,
        UpdateRequestApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}`,
          method: "PATCH",
          body: queryArg.requestUpdate,
        }),
        invalidatesTags: ["requests"],
      }),
      cancelRequest: build.mutation<
        CancelRequestApiResponse,
        CancelRequestApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/cancel`,
          method: "POST",
        }),
        invalidatesTags: ["requests"],
      }),
      addItem: build.mutation<AddItemApiResponse, AddItemApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/items`,
          method: "POST",
          body: queryArg.templateItemIn,
        }),
        invalidatesTags: ["requests"],
      }),
      deleteItem: build.mutation<DeleteItemApiResponse, DeleteItemApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/items/${queryArg.itemId}`,
          method: "DELETE",
        }),
        invalidatesTags: ["requests"],
      }),
      updateItem: build.mutation<UpdateItemApiResponse, UpdateItemApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/items/${queryArg.itemId}`,
          method: "PATCH",
          body: queryArg.itemUpdate,
        }),
        invalidatesTags: ["requests"],
      }),
      rotatePortalLink: build.mutation<
        RotatePortalLinkApiResponse,
        RotatePortalLinkApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/portal-link`,
          method: "POST",
        }),
        invalidatesTags: ["requests"],
      }),
      previewPortal: build.mutation<
        PreviewPortalApiResponse,
        PreviewPortalApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/preview-portal`,
          method: "POST",
        }),
        invalidatesTags: ["requests"],
      }),
      remind: build.mutation<RemindApiResponse, RemindApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/remind`,
          method: "POST",
        }),
        invalidatesTags: ["requests"],
      }),
      sendRequest: build.mutation<SendRequestApiResponse, SendRequestApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/send`,
          method: "POST",
        }),
        invalidatesTags: ["requests"],
      }),
      stopRecurrence: build.mutation<
        StopRecurrenceApiResponse,
        StopRecurrenceApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/requests/${queryArg.requestId}/stop-recurrence`,
          method: "POST",
        }),
        invalidatesTags: ["requests"],
      }),
      getReviewQueue: build.query<
        GetReviewQueueApiResponse,
        GetReviewQueueApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/review-queue`,
          params: {
            limit: queryArg.limit,
            cursor: queryArg.cursor,
          },
        }),
        providesTags: ["uploads"],
      }),
      listTemplates: build.query<ListTemplatesApiResponse, ListTemplatesApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/templates`,
            params: {
              archived: queryArg.archived,
            },
          }),
          providesTags: ["templates"],
        },
      ),
      createTemplate: build.mutation<
        CreateTemplateApiResponse,
        CreateTemplateApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/templates`,
          method: "POST",
          body: queryArg.templateIn,
        }),
        invalidatesTags: ["templates"],
      }),
      archiveTemplate: build.mutation<
        ArchiveTemplateApiResponse,
        ArchiveTemplateApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/templates/${queryArg.templateId}`,
          method: "DELETE",
        }),
        invalidatesTags: ["templates"],
      }),
      getTemplate: build.query<GetTemplateApiResponse, GetTemplateApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/templates/${queryArg.templateId}`,
        }),
        providesTags: ["templates"],
      }),
      replaceTemplate: build.mutation<
        ReplaceTemplateApiResponse,
        ReplaceTemplateApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/templates/${queryArg.templateId}`,
          method: "PUT",
          body: queryArg.templateIn,
        }),
        invalidatesTags: ["templates"],
      }),
      deleteRequestUpload: build.mutation<
        DeleteRequestUploadApiResponse,
        DeleteRequestUploadApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/uploads/${queryArg.uploadId}`,
          method: "DELETE",
        }),
        invalidatesTags: ["uploads"],
      }),
      moveUpload: build.mutation<MoveUploadApiResponse, MoveUploadApiArg>({
        query: (queryArg) => ({
          url: `/api/v1/uploads/${queryArg.uploadId}`,
          method: "PATCH",
          body: queryArg.uploadMove,
        }),
        invalidatesTags: ["uploads"],
      }),
      getDownloadUrl: build.query<
        GetDownloadUrlApiResponse,
        GetDownloadUrlApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/uploads/${queryArg.uploadId}/download-url`,
        }),
        providesTags: ["uploads"],
      }),
      getPreviewUrl: build.query<GetPreviewUrlApiResponse, GetPreviewUrlApiArg>(
        {
          query: (queryArg) => ({
            url: `/api/v1/uploads/${queryArg.uploadId}/preview-url`,
          }),
          providesTags: ["uploads"],
        },
      ),
      revalidateUpload: build.mutation<
        RevalidateUploadApiResponse,
        RevalidateUploadApiArg
      >({
        query: (queryArg) => ({
          url: `/api/v1/uploads/${queryArg.uploadId}/revalidate`,
          method: "POST",
        }),
        invalidatesTags: ["uploads"],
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
export type ListClientsApiResponse =
  /** status 200 Successful Response */ ClientPage;
export type ListClientsApiArg = {
  q?: string | null;
  archived?: boolean;
  limit?: number;
  cursor?: string | null;
};
export type CreateClientApiResponse =
  /** status 201 Successful Response */ ClientOut;
export type CreateClientApiArg = {
  clientCreate: ClientCreate;
};
export type GetClientApiResponse =
  /** status 200 Successful Response */ ClientWorkspace;
export type GetClientApiArg = {
  clientId: string;
};
export type UpdateClientApiResponse =
  /** status 200 Successful Response */ ClientOut;
export type UpdateClientApiArg = {
  clientId: string;
  clientUpdate: ClientUpdate;
};
export type ArchiveClientApiResponse =
  /** status 200 Successful Response */ ClientOut;
export type ArchiveClientApiArg = {
  clientId: string;
  body: ArchiveRequest | null;
};
export type GetSummaryApiResponse =
  /** status 200 Successful Response */ DashboardSummary;
export type GetSummaryApiArg = void;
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
export type ListNotificationsApiResponse =
  /** status 200 Successful Response */ NotificationPage;
export type ListNotificationsApiArg = {
  unread?: boolean;
  limit?: number;
  cursor?: string | null;
};
export type MarkReadApiResponse = unknown;
export type MarkReadApiArg = {
  markRead: MarkRead;
};
export type ListOutboxApiResponse =
  /** status 200 Successful Response */ OutboxPage;
export type ListOutboxApiArg = {
  status?:
    | (
        | "queued"
        | "sent"
        | "delivered"
        | "bounced"
        | "complained"
        | "failed"
        | "suppressed"
      )
    | null;
  limit?: number;
  cursor?: string | null;
};
export type PreviewEmailApiResponse = unknown;
export type PreviewEmailApiArg = {
  messageId: string;
};
export type ProposeNotApplicableApiResponse =
  /** status 200 Successful Response */ PortalView;
export type ProposeNotApplicableApiArg = {
  itemId: string;
  notApplicableIn: NotApplicableIn;
};
export type PortalLogoutApiResponse = unknown;
export type PortalLogoutApiArg = void;
export type GetPortalRequestApiResponse =
  /** status 200 Successful Response */ PortalView;
export type GetPortalRequestApiArg = void;
export type StartPortalSessionApiResponse =
  /** status 200 Successful Response */ SessionStarted;
export type StartPortalSessionApiArg = {
  sessionStart: SessionStart;
};
export type CreateUploadApiResponse =
  /** status 201 Successful Response */ UploadCreated;
export type CreateUploadApiArg = {
  uploadCreate: UploadCreate;
};
export type DeleteUploadApiResponse = unknown;
export type DeleteUploadApiArg = {
  uploadId: string;
};
export type CompleteUploadApiResponse =
  /** status 202 Successful Response */ UploadCompleted;
export type CompleteUploadApiArg = {
  uploadId: string;
};
export type ListRequestsApiResponse =
  /** status 200 Successful Response */ RequestPage;
export type ListRequestsApiArg = {
  status?: ("draft" | "sent" | "in_progress" | "complete" | "cancelled") | null;
  clientId?: string | null;
  dueBefore?: string | null;
  assignedTo?: string | null;
  limit?: number;
  cursor?: string | null;
};
export type CreateRequestApiResponse =
  /** status 201 Successful Response */ RequestDetail;
export type CreateRequestApiArg = {
  requestCreate: RequestCreate;
};
export type ListRecurringApiResponse =
  /** status 200 Successful Response */ RecurringList;
export type ListRecurringApiArg = void;
export type GetRequestApiResponse =
  /** status 200 Successful Response */ RequestDetail;
export type GetRequestApiArg = {
  requestId: string;
};
export type UpdateRequestApiResponse =
  /** status 200 Successful Response */ RequestDetail;
export type UpdateRequestApiArg = {
  requestId: string;
  requestUpdate: RequestUpdate;
};
export type CancelRequestApiResponse =
  /** status 200 Successful Response */ RequestDetail;
export type CancelRequestApiArg = {
  requestId: string;
};
export type AddItemApiResponse =
  /** status 201 Successful Response */ RequestDetail;
export type AddItemApiArg = {
  requestId: string;
  templateItemIn: TemplateItemIn;
};
export type DeleteItemApiResponse = unknown;
export type DeleteItemApiArg = {
  requestId: string;
  itemId: string;
};
export type UpdateItemApiResponse =
  /** status 200 Successful Response */ RequestDetail;
export type UpdateItemApiArg = {
  requestId: string;
  itemId: string;
  itemUpdate: ItemUpdate;
};
export type RotatePortalLinkApiResponse =
  /** status 200 Successful Response */ LinkEmailOut;
export type RotatePortalLinkApiArg = {
  requestId: string;
};
export type PreviewPortalApiResponse =
  /** status 200 Successful Response */ PreviewOut;
export type PreviewPortalApiArg = {
  requestId: string;
};
export type RemindApiResponse =
  /** status 202 Successful Response */ ReminderResult;
export type RemindApiArg = {
  requestId: string;
};
export type SendRequestApiResponse =
  /** status 200 Successful Response */ SendResult;
export type SendRequestApiArg = {
  requestId: string;
};
export type StopRecurrenceApiResponse =
  /** status 200 Successful Response */ RequestDetail;
export type StopRecurrenceApiArg = {
  requestId: string;
};
export type GetReviewQueueApiResponse =
  /** status 200 Successful Response */ ReviewQueuePage;
export type GetReviewQueueApiArg = {
  limit?: number;
  cursor?: string | null;
};
export type ListTemplatesApiResponse =
  /** status 200 Successful Response */ TemplateList;
export type ListTemplatesApiArg = {
  archived?: boolean;
};
export type CreateTemplateApiResponse =
  /** status 201 Successful Response */ TemplateOut;
export type CreateTemplateApiArg = {
  templateIn: TemplateIn;
};
export type ArchiveTemplateApiResponse = unknown;
export type ArchiveTemplateApiArg = {
  templateId: string;
};
export type GetTemplateApiResponse =
  /** status 200 Successful Response */ TemplateOut;
export type GetTemplateApiArg = {
  templateId: string;
};
export type ReplaceTemplateApiResponse =
  /** status 200 Successful Response */ TemplateOut;
export type ReplaceTemplateApiArg = {
  templateId: string;
  templateIn: TemplateIn;
};
export type DeleteRequestUploadApiResponse = unknown;
export type DeleteRequestUploadApiArg = {
  uploadId: string;
};
export type MoveUploadApiResponse =
  /** status 200 Successful Response */ RequestDetail;
export type MoveUploadApiArg = {
  uploadId: string;
  uploadMove: UploadMove;
};
export type GetDownloadUrlApiResponse =
  /** status 200 Successful Response */ DownloadUrlOut;
export type GetDownloadUrlApiArg = {
  uploadId: string;
};
export type GetPreviewUrlApiResponse =
  /** status 200 Successful Response */ DownloadUrlOut;
export type GetPreviewUrlApiArg = {
  uploadId: string;
};
export type RevalidateUploadApiResponse =
  /** status 202 Successful Response */ RevalidateAccepted;
export type RevalidateUploadApiArg = {
  uploadId: string;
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
export type ClientListItem = {
  display_name: string;
  email: string;
  email_status: "ok" | "bounced" | "unsubscribed";
  id: string;
  open_requests: number;
};
export type ClientPage = {
  items: ClientListItem[];
  next_cursor: string | null;
};
export type ClientOut = {
  archived_at: string | null;
  created_at: string;
  display_name: string;
  email: string;
  email_status: "ok" | "bounced" | "unsubscribed";
  external_ref: string | null;
  id: string;
  notes: string | null;
  phone: string | null;
  secondary_names: string[];
  updated_at: string;
};
export type ClientCreate = {
  display_name: string;
  email: string;
  external_ref?: string | null;
  notes?: string | null;
  phone?: string | null;
  secondary_names?: string[];
};
export type Progress = {
  done: number;
  total: number;
};
export type RequestSummary = {
  due_date: string;
  id: string;
  overdue: boolean;
  progress: Progress;
  status: "draft" | "sent" | "in_progress" | "complete" | "cancelled";
  title: string;
};
export type ClientWorkspace = {
  client: ClientOut;
  requests: RequestSummary[];
};
export type ClientUpdate = {
  display_name?: string | null;
  email?: string | null;
  external_ref?: string | null;
  notes?: string | null;
  phone?: string | null;
  secondary_names?: string[] | null;
};
export type ArchiveRequest = {
  cancel_open_requests?: boolean;
};
export type DashboardSummary = {
  /** Items of sent or in-progress requests waiting for staff: received or proposed as not applicable */
  awaiting_review: number;
  /** Done items (accepted or not applicable) of sent or in-progress requests, as a whole percent rounded down; null when they have no items */
  completion_pct: number | null;
  /** Sent or in-progress requests due today or in the next 7 days */
  due_7d: number;
  /** Requests in draft, sent or in progress */
  open: number;
  /** Sent or in-progress requests past their due date */
  overdue: number;
};
export type DocTypeOut = {
  code: string;
  country: string | null;
  label: string;
};
export type DocTypeList = {
  items: DocTypeOut[];
};
export type Reminders = {
  enabled?: boolean;
  interval_days?: number;
  max_reminders?: number;
  overdue_interval_days?: number;
  send_on_due_date?: boolean;
};
export type FirmSettings = {
  ai_confidence_threshold: string;
  ai_enabled: boolean;
  country: string;
  id: string;
  is_demo: boolean;
  name: string;
  plan_code: "trial" | "solo" | "practice" | "firm" | "demo";
  reminder_defaults: Reminders;
  retention_months: number;
  slug: string;
  timezone: string;
  trial_ends_at: string | null;
};
export type RemindersUpdate = {
  enabled?: boolean | null;
  interval_days?: number | null;
  max_reminders?: number | null;
  overdue_interval_days?: number | null;
  send_on_due_date?: boolean | null;
};
export type FirmSettingsUpdate = {
  ai_confidence_threshold?: number | string | null;
  ai_enabled?: boolean | null;
  name?: string | null;
  reminder_defaults?: RemindersUpdate | null;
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
export type NotificationOut = {
  created_at: string;
  id: string;
  kind: string;
  link_path: string | null;
  payload: {
    [key: string]: any;
  };
  read_at: string | null;
  title: string;
};
export type NotificationPage = {
  items: NotificationOut[];
  next_cursor: string | null;
};
export type MarkRead = {
  all?: boolean;
  ids?: string[] | null;
};
export type EmailOut = {
  created_at: string;
  id: string;
  kind: "request_initial" | "reminder" | "item_rejected" | "request_complete";
  reason:
    | (
        | "daily_email_limit"
        | "email_limits_unavailable"
        | "link_no_longer_works"
        | "expired"
        | "nothing_to_replace"
        | "nothing_to_remind"
        | "refused"
      )
    | null;
  request_id: string | null;
  sent_at: string | null;
  status:
    | "queued"
    | "sent"
    | "delivered"
    | "bounced"
    | "complained"
    | "failed"
    | "suppressed";
  subject: string;
  to_email: string;
};
export type OutboxPage = {
  items: EmailOut[];
  next_cursor: string | null;
};
export type PortalFirm = {
  is_demo: boolean;
  name: string;
};
export type PortalUpload = {
  filename: string;
  id: string;
  removable: boolean;
  state:
    | "uploading"
    | "checking"
    | "looks_good"
    | "warning"
    | "rejected_by_staff"
    | "accepted"
    | "file_rejected";
  warning?: string | null;
};
export type PortalItem = {
  allow_multiple: boolean;
  help_text: string | null;
  id: string;
  required: boolean;
  status:
    | "missing"
    | "received"
    | "accepted"
    | "rejected"
    | "not_applicable"
    | "na_proposed";
  status_note: string | null;
  title: string;
  uploads: PortalUpload[];
};
export type PortalRequest = {
  due_date: string;
  status: "draft" | "sent" | "in_progress" | "complete" | "cancelled";
  title: string;
};
export type PortalView = {
  firm: PortalFirm;
  is_preview: boolean;
  items: PortalItem[];
  request: PortalRequest;
};
export type NotApplicableIn = {
  note: string;
};
export type SessionStarted = {
  firm_name: string;
  request_title: string;
};
export type SessionStart = {
  token: string;
};
export type UploadHeaders = {
  "Content-Type": string;
};
export type UploadCreated = {
  expires_at: string;
  headers: UploadHeaders;
  upload_id: string;
  url: string;
};
export type UploadCreate = {
  content_type: "application/pdf" | "image/jpeg" | "image/png";
  filename: string;
  item_id: string;
  size_bytes: number;
};
export type UploadCompleted = {
  state: "checking" | "file_rejected";
};
export type ClientRef = {
  display_name: string;
  id: string;
};
export type RequestListItem = {
  assigned_user_id: string | null;
  client: ClientRef;
  due_date: string;
  id: string;
  overdue: boolean;
  progress: Progress;
  status: "draft" | "sent" | "in_progress" | "complete" | "cancelled";
  title: string;
};
export type RequestPage = {
  items: RequestListItem[];
  next_cursor: string | null;
};
export type RequestItemOut = {
  allow_multiple: boolean;
  expected_doc_type: string;
  help_text: string | null;
  id: string;
  position: number;
  required: boolean;
  reviewed_at: string | null;
  reviewed_by: string | null;
  status:
    | "missing"
    | "received"
    | "accepted"
    | "rejected"
    | "not_applicable"
    | "na_proposed";
  status_note: string | null;
  title: string;
};
export type RecurrenceOut = {
  active: boolean;
  every: "monthly" | "quarterly" | "annual";
  lead_days: number;
  next_send_on: string | null;
};
export type RequestOut = {
  assigned_user_id: string | null;
  cancelled_at: string | null;
  client: ClientRef;
  completed_at: string | null;
  created_at: string;
  created_by: string;
  due_date: string;
  id: string;
  next_reminder_at: string | null;
  overdue: boolean;
  period_end: string | null;
  period_start: string | null;
  progress: Progress;
  recurrence: RecurrenceOut | null;
  reminder_count: number;
  reminders: Reminders;
  sent_at: string | null;
  status: "draft" | "sent" | "in_progress" | "complete" | "cancelled";
  title: string;
  updated_at: string;
};
export type AiCheckOut = {
  checked_at: string;
  confidence: number | null;
  decision: "verified" | "mismatch" | "needs_review" | "unreadable" | "error";
  doc_type: string | null;
  document_year: number | null;
  is_legible: boolean | null;
  name_match_score: number | null;
  period_end: string | null;
  period_start: string | null;
  reason_codes: (
    | "wrong_type"
    | "wrong_period"
    | "name_mismatch"
    | "period_unknown"
    | "low_confidence"
    | "unreadable"
    | "password_protected"
    | "invalid_output"
    | "demo_quota"
    | "provider_unavailable"
    | "provider_refused"
    | "check_failed"
  )[];
};
export type UploadOut = {
  ai_check: AiCheckOut | null;
  content_type: string;
  created_at: string;
  filename: string;
  id: string;
  item_id: string | null;
  page_count: number | null;
  scanned_at: string | null;
  size_bytes: number;
  status:
    "pending_upload" | "scanning" | "clean" | "infected" | "rejected_type";
  uploaded_by_kind: "client" | "staff" | "seed";
};
export type RequestDetail = {
  emails: EmailOut[];
  items: RequestItemOut[];
  request: RequestOut;
  uploads: UploadOut[];
};
export type TemplateItemIn = {
  allow_multiple?: boolean;
  expected_doc_type?: string;
  help_text?: string | null;
  required?: boolean;
  title: string;
};
export type RecurrenceIn = {
  every: "monthly" | "quarterly" | "annual";
  lead_days?: number;
};
export type RequestCreate = {
  assigned_user_id?: string | null;
  client_id: string;
  due_date: string;
  items?: TemplateItemIn[] | null;
  period_end?: string | null;
  period_start?: string | null;
  recurrence?: RecurrenceIn | null;
  reminders?: RemindersUpdate;
  send_now?: boolean;
  template_id?: string | null;
  title: string;
};
export type RecurringRequest = {
  client: ClientRef;
  every: "monthly" | "quarterly" | "annual";
  next_send_on: string;
  request_id: string;
  title: string;
};
export type RecurringList = {
  items: RecurringRequest[];
};
export type RequestUpdate = {
  assigned_user_id?: string | null;
  due_date?: string | null;
  reminders?: RemindersUpdate | null;
  title?: string | null;
};
export type ItemUpdate = {
  position?: number | null;
  status?: ("accepted" | "rejected" | "not_applicable" | "missing") | null;
  status_note?: string | null;
};
export type LinkEmailOut = {
  email_status: "queued" | "suppressed";
  expires_at: string;
};
export type PreviewOut = {
  redirect: "/p/preview";
};
export type ReminderResult = {
  email_status: "queued" | "suppressed";
  next_reminder_at: string | null;
};
export type SendResult = {
  email_status: "queued" | "suppressed";
  expires_at: string;
  sent_at: string;
};
export type ReviewRequestRef = {
  due_date: string;
  id: string;
  period_end: string | null;
  period_start: string | null;
  title: string;
};
export type ReviewQueueItem = {
  client: ClientRef;
  has_problem: boolean;
  item: RequestItemOut;
  request: ReviewRequestRef;
  uploads: UploadOut[];
  waiting_since: string;
};
export type ReviewQueuePage = {
  items: ReviewQueueItem[];
  next_cursor: string | null;
};
export type TemplateSummary = {
  default_recurrence: "none" | "monthly" | "quarterly" | "annual";
  description: string | null;
  id: string;
  is_archived: boolean;
  item_count: number;
  name: string;
  updated_at: string;
};
export type TemplateList = {
  items: TemplateSummary[];
};
export type TemplateItemOut = {
  allow_multiple: boolean;
  expected_doc_type: string;
  help_text: string | null;
  id: string;
  position: number;
  required: boolean;
  title: string;
};
export type TemplateOut = {
  created_at: string;
  default_recurrence: "none" | "monthly" | "quarterly" | "annual";
  description: string | null;
  id: string;
  is_archived: boolean;
  items: TemplateItemOut[];
  name: string;
  updated_at: string;
};
export type TemplateIn = {
  default_recurrence?: "none" | "monthly" | "quarterly" | "annual";
  description?: string | null;
  items: TemplateItemIn[];
  name: string;
};
export type UploadMove = {
  item_id: string;
};
export type DownloadUrlOut = {
  expires_at: string;
  url: string;
};
export type RevalidateAccepted = {
  status?: "queued";
  upload_id: string;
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
  useListClientsQuery,
  useLazyListClientsQuery,
  useCreateClientMutation,
  useGetClientQuery,
  useLazyGetClientQuery,
  useUpdateClientMutation,
  useArchiveClientMutation,
  useGetSummaryQuery,
  useLazyGetSummaryQuery,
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
  useListNotificationsQuery,
  useLazyListNotificationsQuery,
  useMarkReadMutation,
  useListOutboxQuery,
  useLazyListOutboxQuery,
  usePreviewEmailQuery,
  useLazyPreviewEmailQuery,
  useProposeNotApplicableMutation,
  usePortalLogoutMutation,
  useGetPortalRequestQuery,
  useLazyGetPortalRequestQuery,
  useStartPortalSessionMutation,
  useCreateUploadMutation,
  useDeleteUploadMutation,
  useCompleteUploadMutation,
  useListRequestsQuery,
  useLazyListRequestsQuery,
  useCreateRequestMutation,
  useListRecurringQuery,
  useLazyListRecurringQuery,
  useGetRequestQuery,
  useLazyGetRequestQuery,
  useUpdateRequestMutation,
  useCancelRequestMutation,
  useAddItemMutation,
  useDeleteItemMutation,
  useUpdateItemMutation,
  useRotatePortalLinkMutation,
  usePreviewPortalMutation,
  useRemindMutation,
  useSendRequestMutation,
  useStopRecurrenceMutation,
  useGetReviewQueueQuery,
  useLazyGetReviewQueueQuery,
  useListTemplatesQuery,
  useLazyListTemplatesQuery,
  useCreateTemplateMutation,
  useArchiveTemplateMutation,
  useGetTemplateQuery,
  useLazyGetTemplateQuery,
  useReplaceTemplateMutation,
  useDeleteRequestUploadMutation,
  useMoveUploadMutation,
  useGetDownloadUrlQuery,
  useLazyGetDownloadUrlQuery,
  useGetPreviewUrlQuery,
  useLazyGetPreviewUrlQuery,
  useRevalidateUploadMutation,
} = injectedRtkApi;
