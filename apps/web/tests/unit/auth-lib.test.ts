import { describe, expect, it, vi } from "vitest";

import { manualEntryKey } from "@/lib/auth/otpauth";
import { guessCountry } from "@/lib/countries";
import { applyServerErrors, errorMessage, zodResolver } from "@/lib/forms";
import { loginSchema, resetSchema } from "@/lib/auth/schemas";
import { DEFAULT_AFTER_SIGN_IN, safeNext } from "@/lib/safeNext";

describe("safeNext", () => {
  it.each([
    ["/settings", "/settings"],
    ["/clients?q=a#top", "/clients?q=a#top"],
  ])("keeps the same-origin path %s", (value, expected) => {
    expect(safeNext(value)).toBe(expected);
  });

  it.each([
    undefined,
    null,
    "",
    "https://evil.example/",
    "//evil.example/x",
    "/\\evil.example",
    "/\t/evil.example",
    "javascript:alert(1)",
    "settings",
    // dot segments collapse to "//host" after parsing (security review H1)
    "/..//evil.example",
    "/.//evil.example",
    "/a/..//evil.example",
    "/%2e%2e//evil.example",
    "/./\\evil.example",
  ])("falls back for %j", (value) => {
    expect(safeNext(value)).toBe(DEFAULT_AFTER_SIGN_IN);
  });
});

describe("manualEntryKey", () => {
  it("groups the secret in fours", () => {
    const uri =
      "otpauth://totp/ClientFlow:a%40b.c?secret=ABCDEFGHIJKLMNOP&issuer=ClientFlow";
    expect(manualEntryKey(uri)).toBe("ABCD EFGH IJKL MNOP");
  });

  it("returns undefined for a malformed URI", () => {
    expect(manualEntryKey("not a uri")).toBeUndefined();
  });
});

describe("guessCountry", () => {
  it("takes the first offered region from the browser languages", () => {
    expect(guessCountry(["xx", "fr-CA", "en-GB"])).toBe("CA");
    expect(guessCountry(["en-GB"])).toBe("GB");
  });

  it("returns undefined when no region is offered", () => {
    expect(guessCountry(["ja-JP"])).toBeUndefined();
  });
});

describe("zodResolver", () => {
  it("returns the parsed values when valid", async () => {
    const resolve = zodResolver(loginSchema);
    const result = await resolve(
      { email: " a@example.com ", password: "x" },
      undefined,
      { fields: {}, shouldUseNativeValidation: false },
    );
    expect(result).toEqual({
      values: { email: "a@example.com", password: "x" },
      errors: {},
    });
  });

  it("puts each issue on its field, first message wins", async () => {
    const resolve = zodResolver(resetSchema);
    const result = await resolve(
      { new_password: "short", confirm: "other" },
      undefined,
      { fields: {}, shouldUseNativeValidation: false },
    );
    expect(result.errors).toMatchObject({
      new_password: { message: "Use at least 12 characters." },
    });
  });

  it("reports mismatched passwords on the confirm field", async () => {
    const resolve = zodResolver(resetSchema);
    const password = "correct horse battery";
    const result = await resolve(
      { new_password: password, confirm: `${password}!` },
      undefined,
      { fields: {}, shouldUseNativeValidation: false },
    );
    expect(result.errors).toMatchObject({
      confirm: { message: "The passwords don't match." },
    });
  });
});

describe("applyServerErrors", () => {
  const apiError = (errors: unknown[]) => ({
    status: 422,
    data: {
      status: 422,
      code: "validation_failed",
      detail: "Check the fields.",
      errors,
    },
  });

  it("sets known fields and returns no form message", () => {
    const setError = vi.fn();
    const message = applyServerErrors(
      apiError([
        { field: "password", code: "too_common", message: "Too common." },
        {
          field: "password",
          code: "matches_email",
          message: "Like your email.",
        },
      ]),
      setError,
      ["password"],
    );
    expect(message).toBeUndefined();
    expect(setError).toHaveBeenCalledTimes(1);
    expect(setError).toHaveBeenCalledWith(
      "password",
      { type: "too_common", message: "Too common." },
      { shouldFocus: true },
    );
  });

  it("returns the detail when an error matches no field", () => {
    const message = applyServerErrors(
      apiError([{ field: "body", code: "x", message: "x" }]),
      vi.fn(),
      ["password"],
    );
    expect(message).toBe("Check the fields.");
  });
});

describe("errorMessage", () => {
  it.each([
    [
      { status: "FETCH_ERROR", error: "offline" },
      "We couldn't reach ClientFlow",
    ],
    [{ status: 429, data: null }, "Too many attempts"],
    [{ status: 503, data: null }, "having trouble"],
    [
      {
        status: 409,
        data: { status: 409, code: "conflict", detail: "Already set up." },
      },
      "Already set up.",
    ],
  ])("explains %j", (error, expected) => {
    expect(errorMessage(error)).toContain(expected);
  });
});
