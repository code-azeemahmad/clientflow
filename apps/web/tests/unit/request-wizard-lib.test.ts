import { describe, expect, it } from "vitest";
import { z } from "zod";

import { zodResolver } from "@/lib/forms";
import { nextSendText, periodEnd } from "@/lib/requests/recurrence";
import { DEFAULT_REMINDERS, describeReminders } from "@/lib/requests/reminders";
import {
  stepOfField,
  toRequestCreate,
  wizardDefaults,
  wizardSchema,
  type WizardValues,
} from "@/lib/requests/wizard";

const CLIENT = "33333333-3333-4333-8333-333333333333";
const TEMPLATE = "44444444-4444-4444-8444-444444444444";

function values(changes: Partial<WizardValues> = {}): WizardValues {
  return {
    ...wizardDefaults("2026-12-15", CLIENT),
    template_id: TEMPLATE,
    title: "Year end",
    ...changes,
  };
}

describe("toRequestCreate", () => {
  it("sends a template id and no items for a template checklist", () => {
    const body = toRequestCreate(values());

    expect(body.template_id).toBe(TEMPLATE);
    expect(body).not.toHaveProperty("items");
    expect(body.due_date).toBe("2026-12-29");
    expect(body.period_start).toBeNull();
    expect(body.assigned_user_id).toBeNull();
    expect(body.reminders).toMatchObject({ enabled: true, interval_days: 3 });
  });

  it("sends items and no template id for an own checklist", () => {
    const body = toRequestCreate(
      values({
        source: "custom",
        items: [
          {
            title: "Payslips",
            help_text: "",
            expected_doc_type: "payslip",
            required: false,
            allow_multiple: true,
          },
        ],
      }),
    );

    expect(body).not.toHaveProperty("template_id");
    expect(body.items).toEqual([
      {
        title: "Payslips",
        help_text: null,
        expected_doc_type: "payslip",
        required: false,
        allow_multiple: true,
      },
    ]);
  });
});

describe("wizardSchema", () => {
  it("needs a template when the checklist comes from one", () => {
    const result = wizardSchema.safeParse(values({ template_id: "" }));
    expect(result.error?.issues.map((issue) => issue.path.join("."))).toEqual([
      "template_id",
    ]);
  });

  it("refuses a period that ends before it starts, or an end without a start", () => {
    const backwards = wizardSchema.safeParse(
      values({ period_start: "2026-03-31", period_end: "2026-01-01" }),
    );
    const endOnly = wizardSchema.safeParse(
      values({ period_end: "2026-03-31" }),
    );

    expect(backwards.error?.issues[0]?.path).toEqual(["period_end"]);
    expect(endOnly.error?.issues[0]?.path).toEqual(["period_start"]);
  });

  it("refuses reminder numbers out of range or empty", () => {
    const result = wizardSchema.safeParse(
      values({
        reminders: {
          ...DEFAULT_REMINDERS,
          interval_days: 31,
          overdue_interval_days: Number.NaN,
          max_reminders: 21,
        },
      }),
    );

    expect(result.error?.issues.map((issue) => issue.path.join("."))).toEqual([
      "reminders.interval_days",
      "reminders.overdue_interval_days",
      "reminders.max_reminders",
    ]);
  });
});

describe("recurrence", () => {
  const quarterly = { recurrence: "quarterly", period_start: "2027-01-01" };

  it.each([
    ["2027-01-01", "monthly", "2027-01-31"],
    ["2027-01-01", "quarterly", "2027-03-31"],
    ["2026-11-01", "quarterly", "2027-01-31"],
    ["2027-01-31", "monthly", "2027-02-27"], // as the API: the 28th starts the next one
    ["2027-04-06", "annual", "2028-04-05"],
    ["2024-02-29", "annual", "2025-02-27"],
  ] as const)("a period from %s, %s, ends on %s", (start, every, end) => {
    expect(periodEnd(start, every)).toBe(end);
  });

  it("needs a period, and a due date within 90 days after it", () => {
    const paths = (changes: object) =>
      wizardSchema
        .safeParse(values({ ...quarterly, ...changes } as never))
        .error?.issues.map((issue) => issue.path.join("."));

    expect(paths({ period_start: "" })).toEqual(["period_start"]);
    expect(paths({ due_date: "2027-03-31" })).toEqual(["due_date"]);
    expect(paths({ due_date: "2027-06-30" })).toEqual(["due_date"]);
    expect(paths({ due_date: "2027-04-01" })).toBeUndefined();
    expect(paths({ due_date: "2027-06-29" })).toBeUndefined();
  });

  it("leaves the period's end to the API", () => {
    const body = toRequestCreate(
      values({ ...quarterly, period_end: "2027-02-01" } as never),
      true,
    );

    expect(body).toMatchObject({
      recurrence: { every: "quarterly" },
      period_start: "2027-01-01",
      period_end: null,
      send_now: true,
    });
  });

  it("says when a request is waiting rather than a day in the past", () => {
    expect(nextSendText("2027-03-29", "2027-03-29")).toBe("29 Mar 2027");
    expect(nextSendText("2027-03-29", "2027-03-30")).toBe(
      "As soon as it can be sent",
    );
  });
});

describe("describeReminders", () => {
  it.each([
    [{}, "Every 3 days, at most 6; every 2 days once overdue"],
    [{ interval_days: 1, overdue_interval_days: 1 }, "Every day, at most 6"],
    [{ enabled: false }, "Off"],
    [{ max_reminders: 0 }, "Off"],
  ])("%o", (reminders, text) => {
    expect(describeReminders(reminders)).toBe(text);
  });
});

describe("stepOfField", () => {
  it.each([
    ["client_id", 0],
    ["template_id", 1],
    ["items.3.title", 1],
    ["due_date", 2],
    ["reminders.interval_days", 2],
    ["body", 3],
  ])("puts %s on step %i", (field, step) => {
    expect(stepOfField(field)).toBe(step);
  });
});

describe("zodResolver with nested fields", () => {
  it("puts an item's error on that item", async () => {
    const schema = z.object({
      name: z.string().min(1, "Name"),
      items: z.array(z.object({ title: z.string().min(1, "Title") })),
    });
    const resolve = zodResolver(schema);

    const result = await resolve(
      { name: "", items: [{ title: "ok" }, { title: "" }] },
      undefined,
      { fields: {}, shouldUseNativeValidation: undefined },
    );

    expect(result.errors).toEqual({
      name: { type: "too_small", message: "Name" },
      items: [undefined, { title: { type: "too_small", message: "Title" } }],
    });
  });
});

describe("wizardSchema with an own checklist", () => {
  it("checks each item and points at it", () => {
    const result = wizardSchema.safeParse(
      values({
        source: "custom",
        items: [
          {
            title: "",
            help_text: "",
            expected_doc_type: "other",
            required: true,
            allow_multiple: true,
          },
        ],
      }),
    );

    expect(result.error?.issues.map((issue) => issue.path.join("."))).toEqual([
      "items.0.title",
    ]);
  });
});

describe("reminders switched off", () => {
  it("are not checked, and only the switch is sent", () => {
    const off = values({
      reminders: {
        ...DEFAULT_REMINDERS,
        enabled: false,
        interval_days: Number.NaN,
      },
    });

    expect(wizardSchema.safeParse(off).success).toBe(true);
    expect(toRequestCreate(off).reminders).toEqual({ enabled: false });
  });
});

describe("zodResolver edge cases", () => {
  it("keeps the first error of a field and an error on a parent over its children", async () => {
    const schema = z.object({
      items: z
        .array(z.object({ title: z.string().min(1, "Title") }))
        .min(5, "Five"),
    });

    const result = await zodResolver(schema)(
      { items: [{ title: "" }] },
      undefined,
      {
        fields: {},
        shouldUseNativeValidation: undefined,
      },
    );

    // zod reports the item first, then the array: the item error stays.
    expect(result.errors).toEqual({
      items: [{ title: { type: "too_small", message: "Title" } }],
    });
  });
});
