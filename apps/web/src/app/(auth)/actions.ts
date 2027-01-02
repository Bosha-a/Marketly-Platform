"use server";

import { redirect } from "next/navigation";
import { safeNext } from "@/lib/auth/safe-next";
import {
  firstFieldErrors,
  newPasswordSchema,
  resetRequestSchema,
  signInSchema,
  signUpSchema,
} from "@/lib/auth/validation";
import { createServerSupabase } from "@/lib/supabase/server";

export type AuthActionState = {
  fieldErrors?: Record<string, string>;
  formError?: string;
  message?: string;
  unconfirmedEmail?: string;
};

type AuthLikeError = {
  code?: string;
  message?: string;
  status?: number;
};

/** Network failure or Auth outage: unrelated to the account, so safe to report. */
function isTransportError(error: (AuthLikeError & { name?: string }) | null | undefined): boolean {
  return (
    error?.name === "AuthRetryableFetchError" ||
    error?.status === 0 ||
    (typeof error?.status === "number" && error.status >= 500)
  );
}

function isRateLimitError(error: AuthLikeError | null | undefined): boolean {
  return (
    error?.status === 429 ||
    error?.code === "over_request_rate_limit" ||
    error?.code === "over_email_send_rate_limit"
  );
}

export async function signUp(
  _prevState: AuthActionState,
  formData: FormData,
): Promise<AuthActionState> {
  const parsed = signUpSchema.safeParse({
    email: formData.get("email"),
    password: formData.get("password"),
  });

  if (!parsed.success) {
    return { fieldErrors: firstFieldErrors(parsed) };
  }

  const supabase = await createServerSupabase();
  const { error } = await supabase.auth.signUp({
    email: parsed.data.email,
    password: parsed.data.password,
  });

  if (isRateLimitError(error)) {
    return { formError: "Too many attempts. Try again in a few minutes." };
  }
  if (isTransportError(error)) {
    return { formError: "We couldn't reach the sign-up service. Try again." };
  }

  redirect(`/check-email?email=${encodeURIComponent(parsed.data.email)}`);
}

export async function signIn(
  _prevState: AuthActionState,
  formData: FormData,
): Promise<AuthActionState> {
  const parsed = signInSchema.safeParse({
    email: formData.get("email"),
    password: formData.get("password"),
  });

  if (!parsed.success) {
    return { fieldErrors: firstFieldErrors(parsed) };
  }

  const supabase = await createServerSupabase();
  const { error } = await supabase.auth.signInWithPassword({
    email: parsed.data.email,
    password: parsed.data.password,
  });

  if (error) {
    if (isRateLimitError(error)) {
      return { formError: "Too many attempts. Try again in a few minutes." };
    }
    if (error.code === "email_not_confirmed") {
      return {
        formError: "Confirm your email first. We can resend the link.",
        unconfirmedEmail: parsed.data.email,
      };
    }
    return { formError: "Email or password is incorrect." };
  }

  const rawNext = formData.get("next");
  redirect(safeNext(typeof rawNext === "string" ? rawNext : null));
}

export async function resendConfirmation(
  _prevState: AuthActionState,
  formData: FormData,
): Promise<AuthActionState> {
  const parsed = resetRequestSchema.safeParse({
    email: formData.get("email"),
  });

  if (!parsed.success) {
    return { fieldErrors: firstFieldErrors(parsed) };
  }

  const supabase = await createServerSupabase();
  const { error } = await supabase.auth.resend({
    type: "signup",
    email: parsed.data.email,
  });

  if (isRateLimitError(error)) {
    return { formError: "Too many attempts. Try again in a few minutes." };
  }

  return { message: "Check your email to confirm your account." };
}

export async function signOut(): Promise<never> {
  const supabase = await createServerSupabase();
  const { error } = await supabase.auth.signOut({ scope: "local" });
  if (error) {
    // supabase-js keeps the session cookies when the sign-out call fails, so the
    // user is still signed in. Say so instead of showing the signed-out page.
    console.warn("signOut error code:", error.code ?? "unknown");
    // When the local session is already gone, "/" would bounce to sign-in and drop the
    // notice, so send the warning to a public page instead.
    const { data } = await supabase.auth.getClaims();
    if (!data?.claims) {
      redirect("/sign-in?message=Signed%20out%20here%2C%20but%20the%20server%20session%20may%20still%20be%20active.");
    }
    redirect("/settings/account?message=Sign-out%20failed.%20Try%20again.");
  }
  redirect("/sign-in");
}

export async function requestPasswordReset(
  _prevState: AuthActionState,
  formData: FormData,
): Promise<AuthActionState> {
  const parsed = resetRequestSchema.safeParse({
    email: formData.get("email"),
  });

  if (!parsed.success) {
    return { fieldErrors: firstFieldErrors(parsed) };
  }

  const supabase = await createServerSupabase();
  const { error } = await supabase.auth.resetPasswordForEmail(parsed.data.email);
  if (error) {
    console.warn("resetPasswordForEmail error code:", error.code ?? "unknown");
  }

  return { message: "If an account exists for that email, we sent a reset link." };
}

export async function updatePassword(
  _prevState: AuthActionState,
  formData: FormData,
): Promise<AuthActionState> {
  const supabase = await createServerSupabase();
  const { data } = await supabase.auth.getClaims();
  if (!data?.claims) {
    redirect("/forgot-password");
  }

  // The form carries the subject the recovery link signed in. If another sign-in
  // replaced the session since (e.g. in another tab), refuse instead of changing
  // the password of whoever is signed in now.
  const subject = formData.get("subject");
  if (typeof subject !== "string" || subject !== data.claims.sub) {
    return { formError: "Your session changed. Open the reset link from your email again." };
  }

  const parsed = newPasswordSchema.safeParse({
    password: formData.get("password"),
  });

  if (!parsed.success) {
    return { fieldErrors: firstFieldErrors(parsed) };
  }

  const { error } = await supabase.auth.updateUser({
    password: parsed.data.password,
  });

  if (error) {
    if (isRateLimitError(error)) {
      return { formError: "Too many attempts. Try again in a few minutes." };
    }
    return { formError: "Could not update your password. Request a new reset link." };
  }

  // End the link's session, so a reset link can't leave someone signed in to another account.
  await supabase.auth.signOut({ scope: "local" });
  redirect("/sign-in?message=Your%20password%20was%20updated.%20Sign%20in%20with%20it.");
}
