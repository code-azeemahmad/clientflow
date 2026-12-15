"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import {
  useCancelInviteMutation,
  useInviteMemberMutation,
  useListInvitesQuery,
  type MeResponse,
} from "@/lib/api/generated";
import {
  applyServerErrors,
  errorMessage,
  problemOf,
  statusOf,
  zodResolver,
} from "@/lib/forms";
import { formatDate } from "@/lib/format";
import { inviteSchema, type InviteValues } from "@/lib/settings/schemas";

const ROLE_OPTIONS = [
  { value: "staff", label: "Staff" },
  { value: "owner", label: "Owner" },
] as const;

type Result = { tone: "success" | "danger"; text: string };

function inviteError(error: unknown): string {
  const status = statusOf(error);
  if (status === 402) {
    const limit = problemOf(error)?.limit;
    return limit
      ? `Your plan has ${limit} seats and pending invitations count. Cancel one or upgrade.`
      : "Your plan has no free seats. Cancel an invitation or upgrade.";
  }
  return errorMessage(error);
}

/** Owner only: invite by email (a pending invitation takes a seat), see and cancel pending ones. */
export function InvitesPanel({ me }: { me: MeResponse }) {
  const { data, error, isLoading } = useListInvitesQuery();
  const [invite] = useInviteMemberMutation();
  const [cancel] = useCancelInviteMutation();
  const [cancellingId, setCancellingId] = useState<string>();
  const [result, setResult] = useState<Result>();
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<InviteValues>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { email: "", role: "staff" },
  });

  const onSubmit = handleSubmit(async (values) => {
    setResult(undefined);
    try {
      const sent = await invite({ inviteRequest: values }).unwrap();
      reset({ email: "", role: values.role });
      setResult({
        tone: "success",
        text: `Invitation sent to ${sent.email}. The link works until ${formatDate(sent.expires_at, me.firm.timezone)}.`,
      });
    } catch (inviteFailure) {
      // Field problems land under their fields; anything else comes back as a message.
      const formLevelError = applyServerErrors(inviteFailure, setError, [
        "email",
        "role",
      ]);
      if (formLevelError)
        setResult({ tone: "danger", text: inviteError(inviteFailure) });
    }
  });

  async function cancelInvite(id: string, email: string) {
    setResult(undefined);
    setCancellingId(id);
    try {
      await cancel({ inviteId: id }).unwrap();
      setResult({
        tone: "success",
        text: `The invitation to ${email} was cancelled.`,
      });
    } catch (cancelFailure) {
      setResult({ tone: "danger", text: errorMessage(cancelFailure) });
    } finally {
      setCancellingId(undefined);
    }
  }

  return (
    <section aria-labelledby="invites-heading" className="flex flex-col gap-3">
      <h2 id="invites-heading" className="text-lg font-semibold">
        Invitations
      </h2>
      {result ? <Alert tone={result.tone}>{result.text}</Alert> : null}
      {me.is_demo ? (
        <Alert tone="info">The demo workspace cannot invite people.</Alert>
      ) : (
        <form
          onSubmit={onSubmit}
          noValidate
          className="flex flex-col gap-3 sm:flex-row sm:items-start"
        >
          <div className="flex-1">
            <TextField
              label="Email"
              type="email"
              autoComplete="off"
              error={errors.email?.message}
              {...register("email")}
            />
          </div>
          <SelectField
            label="Role"
            options={ROLE_OPTIONS}
            error={errors.role?.message}
            {...register("role")}
          />
          <Button type="submit" loading={isSubmitting} className="sm:mt-6">
            Send invitation
          </Button>
        </form>
      )}
      {isLoading ? (
        <p className="text-sm text-muted">Loading invitations…</p>
      ) : null}
      {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      {data && data.items.length === 0 ? (
        <p className="text-sm text-muted">No pending invitations.</p>
      ) : null}
      {data && data.items.length > 0 ? (
        <ul
          aria-label="Pending invitations"
          className="divide-y divide-border rounded-card border border-border bg-surface"
        >
          {data.items.map((item) => (
            <li
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm"
            >
              <div>
                <p className="font-medium">{item.email}</p>
                <p className="text-xs text-muted">
                  {item.role === "owner" ? "Owner" : "Staff"}
                  {item.invited_by_name
                    ? ` · invited by ${item.invited_by_name}`
                    : ""}{" "}
                  · expires {formatDate(item.expires_at, me.firm.timezone)}
                </p>
              </div>
              <Button
                variant="ghost"
                loading={cancellingId === item.id}
                disabled={cancellingId !== undefined}
                aria-label={`Cancel the invitation to ${item.email}`}
                onClick={() => void cancelInvite(item.id, item.email)}
              >
                Cancel
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
