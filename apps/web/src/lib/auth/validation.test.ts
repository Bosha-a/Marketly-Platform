import { describe, expect, it } from "vitest";
import {
  firstFieldErrors,
  newPasswordSchema,
  resetRequestSchema,
  signInSchema,
  signUpSchema,
} from "./validation";

describe("auth validation schemas", () => {
  it("enforces password min/max length on sign-up and new password", () => {
    const shortRes = signUpSchema.safeParse({ email: "a@example.com", password: "short" });
    expect(shortRes.success).toBe(false);
    expect(firstFieldErrors(shortRes).password).toBe("Password must be at least 10 characters");

    const longRes = newPasswordSchema.safeParse({ password: "a".repeat(73) });
    expect(longRes.success).toBe(false);
    expect(firstFieldErrors(longRes).password).toBe("Password must be at most 72 characters");
  });

  it("requires a letter and a number", () => {
    for (const password of ["1234567890", "abcdefghijk"]) {
      const res = newPasswordSchema.safeParse({ password });
      expect(firstFieldErrors(res).password).toBe("Password must include a letter and a number");
    }
    expect(newPasswordSchema.safeParse({ password: "abcdefghi1" }).success).toBe(true);
  });

  it("validates email format on sign-up and reset request", () => {
    const badSignUp = signUpSchema.safeParse({ email: "not-an-email", password: "password123" });
    expect(badSignUp.success).toBe(false);
    expect(firstFieldErrors(badSignUp).email).toBe("Enter a valid email address");

    const badReset = resetRequestSchema.safeParse({ email: "bad" });
    expect(badReset.success).toBe(false);
    expect(firstFieldErrors(badReset).email).toBe("Enter a valid email address");
  });

  it("does not length-check sign-in password beyond non-empty", () => {
    const res = signInSchema.safeParse({ email: "a@example.com", password: "x" });
    expect(res.success).toBe(true);

    const empty = signInSchema.safeParse({ email: "a@example.com", password: "" });
    expect(empty.success).toBe(false);
    expect(firstFieldErrors(empty).password).toBe("Enter your password");
  });
});
