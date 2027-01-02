import { z } from "zod";

const emailSchema = z
  .string({ error: "Enter a valid email address" })
  .trim()
  .min(1, "Enter a valid email address")
  .max(254, "Enter a valid email address")
  .email("Enter a valid email address");

const policyPasswordSchema = z
  .string({ error: "Password must be at least 10 characters" })
  .min(10, "Password must be at least 10 characters")
  .max(72, "Password must be at most 72 characters")
  // The same rule as `password_requirements` in supabase/config.jsonc.
  .regex(/[A-Za-z]/, "Password must include a letter and a number")
  .regex(/[0-9]/, "Password must include a letter and a number");

export const signUpSchema = z.object({
  email: emailSchema,
  password: policyPasswordSchema,
});

export const signInSchema = z.object({
  email: z
    .string({ error: "Enter a valid email address" })
    .trim()
    .email("Enter a valid email address"),
  password: z.string({ error: "Enter your password" }).min(1, "Enter your password"),
});

export const resetRequestSchema = z.object({
  email: z
    .string({ error: "Enter a valid email address" })
    .trim()
    .email("Enter a valid email address"),
});

export const newPasswordSchema = z.object({
  password: policyPasswordSchema,
});

export function firstFieldErrors<T>(
  result: z.ZodSafeParseResult<T>,
): Record<string, string> {
  if (result.success) {
    return {};
  }
  const errors: Record<string, string> = {};
  for (const issue of result.error.issues) {
    const key = issue.path[0];
    if (typeof key === "string" && !(key in errors)) {
      errors[key] = issue.message;
    }
  }
  return errors;
}
