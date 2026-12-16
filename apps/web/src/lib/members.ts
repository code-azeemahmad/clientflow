import type { Member } from "@/lib/api/generated";

/** Assignee choices: "Nobody" first, then each member by name. */
export function memberOptions(members: readonly Member[]) {
  return [
    { value: "", label: "Nobody" },
    ...members.map((member) => ({
      value: member.user_id,
      label: member.full_name,
    })),
  ];
}
