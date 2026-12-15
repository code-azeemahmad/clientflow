"use client";

import { useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import {
  api,
  useListMembersQuery,
  useRemoveMemberMutation,
  type Member,
  type MeResponse,
} from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";
import { useAppDispatch } from "@/store";

const ROLE_LABELS = { owner: "Owner", staff: "Staff" } as const;

/** Everyone in the firm. Owners can remove a member (or leave) after confirming inline. */
export function MembersPanel({ me }: { me: MeResponse }) {
  const dispatch = useAppDispatch();
  const { data, error, isLoading } = useListMembersQuery();
  const [remove, { isLoading: removing }] = useRemoveMemberMutation();
  const [confirming, setConfirming] = useState<string>();
  // After "Keep", focus goes back to the row's Remove/Leave button (it was unmounted).
  const returnFocusTo = useRef<string>(undefined);
  const [result, setResult] = useState<{
    tone: "success" | "danger";
    text: string;
  }>();
  const isOwner = me.role === "owner";

  useEffect(() => {
    if (confirming || !returnFocusTo.current) return;
    document.getElementById(triggerId(returnFocusTo.current))?.focus();
    returnFocusTo.current = undefined;
  }, [confirming]);

  function keep(member: Member) {
    returnFocusTo.current = member.user_id;
    setConfirming(undefined);
  }

  async function confirmRemove(member: Member) {
    setResult(undefined);
    try {
      await remove({ userId: member.user_id }).unwrap();
      setConfirming(undefined);
      if (member.user_id === me.user.id) {
        // Leaving ends this session in the firm.
        // A full page load on purpose: it wipes the signed-out user's cached data from
        // memory, which a client navigation would leave in the store (racing the staff
        // gate). `replace`, so Back cannot return to the signed-in page.
        window.location.replace("/login?notice=signed_out");
        return;
      }
      // Seat usage; not on leaving (above), where /auth/me would race the redirect.
      dispatch(api.util.invalidateTags(["auth"]));
      setResult({ tone: "success", text: `${member.full_name} was removed.` });
    } catch (removeError) {
      setConfirming(undefined);
      setResult({ tone: "danger", text: errorMessage(removeError) });
    }
  }

  if (isLoading) return <p className="text-sm text-muted">Loading members…</p>;
  if (error || !data) return <Alert tone="danger">{errorMessage(error)}</Alert>;

  return (
    <section aria-labelledby="members-heading" className="flex flex-col gap-3">
      <h2 id="members-heading" className="text-lg font-semibold">
        Members
      </h2>
      {result ? <Alert tone={result.tone}>{result.text}</Alert> : null}
      <div className="overflow-x-auto rounded-card border border-border bg-surface">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border text-xs text-muted">
            <tr>
              <th scope="col" className="px-4 py-2 font-medium">
                Name
              </th>
              <th scope="col" className="px-4 py-2 font-medium">
                Email
              </th>
              <th scope="col" className="px-4 py-2 font-medium">
                Role
              </th>
              {isOwner ? (
                <th scope="col" className="px-4 py-2 font-medium">
                  <span className="sr-only">Actions</span>
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {data.items.map((member) => {
              const isMe = member.user_id === me.user.id;
              return (
                <tr
                  key={member.user_id}
                  className="border-b border-border last:border-0"
                >
                  <td className="px-4 py-2">
                    {member.full_name}
                    {isMe ? <span className="text-muted"> (you)</span> : null}
                  </td>
                  <td className="px-4 py-2 text-muted">{member.email}</td>
                  <td className="px-4 py-2">{ROLE_LABELS[member.role]}</td>
                  {isOwner ? (
                    <td className="px-4 py-2 text-right">
                      {confirming === member.user_id ? (
                        <ConfirmRemove
                          question={
                            isMe
                              ? "Leave this practice?"
                              : `Remove ${member.full_name}?`
                          }
                          action={isMe ? "Leave" : "Remove"}
                          busy={removing}
                          onConfirm={() => void confirmRemove(member)}
                          onKeep={() => keep(member)}
                        />
                      ) : (
                        <Button
                          id={triggerId(member.user_id)}
                          variant="ghost"
                          aria-label={
                            isMe
                              ? "Leave this practice"
                              : `Remove ${member.full_name}`
                          }
                          onClick={() => setConfirming(member.user_id)}
                        >
                          {isMe ? "Leave" : "Remove"}
                        </Button>
                      )}
                    </td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function triggerId(userId: string): string {
  return `remove-member-${userId}`;
}

/** The inline "are you sure?": focus starts on Keep, the safe choice. */
function ConfirmRemove({
  question,
  action,
  busy,
  onConfirm,
  onKeep,
}: {
  question: string;
  action: string;
  busy: boolean;
  onConfirm: () => void;
  onKeep: () => void;
}) {
  const keepButton = useRef<HTMLButtonElement>(null);
  useEffect(() => keepButton.current?.focus(), []);
  return (
    <span
      role="group"
      aria-label={question}
      className="inline-flex items-center gap-2"
    >
      <span>{question}</span>
      <Button variant="danger" loading={busy} onClick={onConfirm}>
        {action}
      </Button>
      <Button ref={keepButton} variant="ghost" onClick={onKeep}>
        Keep
      </Button>
    </span>
  );
}
