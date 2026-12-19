import type { EmailOut } from "@/lib/api/generated";

export const EMAIL_KIND: Record<EmailOut["kind"], string> = {
  request_initial: "Request link",
  reminder: "Reminder",
  item_rejected: "Please replace",
  request_complete: "All done",
};

/** Why an email was not sent, and what staff can do about it. */
export const NOT_SENT_REASON: Record<
  NonNullable<EmailOut["reason"]>,
  string
> = {
  daily_email_limit:
    "The daily email limit was reached. Tell the client another way, or email them a new link tomorrow.",
  email_limits_unavailable:
    "We could not check the daily email limit. Email the client a new link from the request.",
  link_no_longer_works:
    "The client's link had stopped working. Email them a new one from the request.",
  expired:
    "It waited too long to be sent. Email the client a new link from the request.",
  nothing_to_replace: "Nothing was left to replace.",
  nothing_to_remind: "Nothing was left to ask for.",
  refused:
    "Our email service refused it. Check the client's email address, then email them a new link.",
};
