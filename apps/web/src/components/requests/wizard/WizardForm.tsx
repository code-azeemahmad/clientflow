"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  FormProvider,
  useForm,
  type FieldErrors,
  type Path,
} from "react-hook-form";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageHeading } from "@/components/ui/PageHeading";
import { useCreateRequestMutation, type Reminders } from "@/lib/api/generated";
import { todayIn } from "@/lib/format";
import { errorMessage, problemOf, statusOf, zodResolver } from "@/lib/forms";
import { isUuid } from "@/lib/ids";
import {
  STEPS,
  stepOfField,
  toRequestCreate,
  wizardDefaults,
  wizardSchema,
  type WizardValues,
} from "@/lib/requests/wizard";

import { ChecklistStep } from "./ChecklistStep";
import { ClientStep } from "./ClientStep";
import { DetailsStep } from "./DetailsStep";
import { ReviewStep } from "./ReviewStep";
import { Stepper } from "./Stepper";

const REVIEW = STEPS.length - 1;
const RECHECK = "Some answers need another look.";
const LIMIT_REACHED =
  "A daily limit is reached, so this can't be sent now and nothing was created. Save it as a draft and send it later.";

export function WizardForm({
  timeZone,
  reminderDefaults,
}: {
  timeZone: string;
  reminderDefaults: Reminders;
}) {
  const router = useRouter();
  const params = useSearchParams();
  const preselected = params.get("client") ?? "";
  const today = todayIn(timeZone);
  const [step, setStep] = useState(0);
  const [formError, setFormError] = useState<string>();
  const [sending, setSending] = useState(false);
  const [create] = useCreateRequestMutation();
  const stepHeading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);
  const form = useForm<WizardValues>({
    resolver: zodResolver(wizardSchema),
    defaultValues: wizardDefaults(
      today,
      isUuid(preselected) ? preselected : "",
      reminderDefaults,
    ),
  });

  // Each step replaces the previous one: tell screen readers and keyboard users where they are.
  useEffect(() => {
    if (!moved.current) return;
    stepHeading.current?.focus();
  }, [step]);

  function goTo(index: number) {
    moved.current = true;
    setStep(index);
  }

  async function next() {
    const fields = STEPS[step]?.fields ?? [];
    if (await form.trigger([...fields], { shouldFocus: true })) {
      setFormError(undefined);
      goTo(step + 1);
    }
  }

  async function submit(values: WizardValues, sendNow: boolean) {
    setFormError(undefined);
    setSending(sendNow);
    try {
      const created = await create({
        requestCreate: toRequestCreate(values, sendNow),
      }).unwrap();
      router.push(`/requests/${created.request.id}`);
    } catch (error) {
      if (sendNow && statusOf(error) === 429) setFormError(LIMIT_REACHED);
      else showServerError(error);
    }
  }

  const finish = (sendNow: boolean) =>
    form.handleSubmit((values) => submit(values, sendNow), invalid)();

  /** Client-side check failed on the last step: open the first step with an error. */
  function invalid(errors: FieldErrors<WizardValues>) {
    const steps = Object.keys(errors).map(stepOfField);
    goTo(Math.min(REVIEW, ...steps));
    setFormError(RECHECK);
  }

  function showServerError(error: unknown) {
    const fieldErrors = (problemOf(error)?.errors ?? []).filter(
      (item) => stepOfField(item.field) !== REVIEW,
    );
    for (const item of fieldErrors) {
      form.setError(item.field as Path<WizardValues>, {
        type: item.code,
        message: item.message,
      });
    }
    if (fieldErrors.length === 0) {
      setFormError(errorMessage(error));
      return;
    }
    goTo(Math.min(...fieldErrors.map((item) => stepOfField(item.field))));
    setFormError(RECHECK);
  }

  const current = STEPS[step];
  const submitting = form.formState.isSubmitting;
  return (
    <div className="flex flex-col gap-6">
      <PageHeading>New request</PageHeading>
      <Stepper
        current={step}
        onSelect={(index) => index < step && goTo(index)}
      />
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <FormProvider {...form}>
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            if (step === REVIEW) void finish(true);
            else void next();
          }}
          className="flex flex-col gap-6"
        >
          <Card className="flex flex-col gap-4">
            <h2
              ref={stepHeading}
              tabIndex={-1}
              className="text-xs font-medium tracking-wide text-muted uppercase focus:outline-none"
            >
              Step {step + 1} of {STEPS.length}: {current?.label}
            </h2>
            {step === 0 ? <ClientStep /> : null}
            {step === 1 ? <ChecklistStep /> : null}
            {step === 2 ? <DetailsStep today={today} /> : null}
            {step === REVIEW ? <ReviewStep /> : null}
          </Card>
          <div className="flex gap-2">
            {step > 0 ? (
              <Button variant="secondary" onClick={() => goTo(step - 1)}>
                Back
              </Button>
            ) : null}
            <Button
              type="submit"
              loading={submitting && sending}
              disabled={submitting}
              // A double click on the last "Continue" lands here: it must not email the client.
              onClick={(event) => {
                if (step === REVIEW && event.detail > 1) event.preventDefault();
              }}
            >
              {step === REVIEW ? "Create and send" : "Continue"}
            </Button>
            {step === REVIEW ? (
              <Button
                variant="secondary"
                loading={submitting && !sending}
                disabled={submitting}
                onClick={() => void finish(false)}
              >
                Save as draft
              </Button>
            ) : null}
          </div>
        </form>
      </FormProvider>
    </div>
  );
}
