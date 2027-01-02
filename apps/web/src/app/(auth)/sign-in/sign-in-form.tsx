"use client";

import Link from "next/link";
import { useActionState } from "react";
import { Field } from "@/components/Field";
import { resendConfirmation, signIn, type AuthActionState } from "../actions";

const initialState: AuthActionState = {};

export function SignInForm({ next }: { next: string }) {
  const [state, formAction, pending] = useActionState(signIn, initialState);
  const [resendState, resendAction, resendPending] = useActionState(
    resendConfirmation,
    initialState,
  );

  return (
    <main className="grid gap-4">
      <h1>Sign in</h1>
      <form action={formAction} className="grid gap-4" noValidate>
        <input type="hidden" name="next" value={next} />

        <Field
          id="email"
          label="Email"
          name="email"
          type="email"
          autoComplete="email"
          required
          dir="auto"
          error={state.fieldErrors?.email}
        />

        <Field
          id="password"
          label="Password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          error={state.fieldErrors?.password}
        />

        {state.formError && (
          <p role="alert">
            {state.formError}
          </p>
        )}

        <button type="submit" disabled={pending} className="btn-main">
          {pending ? "Working…" : "Sign in"}
        </button>
      </form>

      {state.unconfirmedEmail && (
        <form action={resendAction}>
          <input type="hidden" name="email" value={state.unconfirmedEmail} />
          <button type="submit" disabled={resendPending}>
            {resendPending ? "Working…" : "Resend confirmation email"}
          </button>
          {resendState.message && (
            <p role="status">
              {resendState.message}
            </p>
          )}
          {resendState.formError && (
            <p role="alert">
              {resendState.formError}
            </p>
          )}
        </form>
      )}

      <p>
        <Link href="/forgot-password">Forgot password?</Link>
      </p>
      <p>
        Need an account? <Link href="/sign-up">Sign up</Link>
      </p>
    </main>
  );
}
