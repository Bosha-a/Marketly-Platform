"use client";

import Link from "next/link";
import { useActionState } from "react";
import { Field } from "@/components/Field";
import { requestPasswordReset, type AuthActionState } from "../actions";

const initialState: AuthActionState = {};

export default function ForgotPasswordPage() {
  const [state, formAction, pending] = useActionState(requestPasswordReset, initialState);

  return (
    <main className="grid gap-4">
      <h1>Reset your password</h1>
      <form action={formAction} className="grid gap-4" noValidate>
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
        {state.formError && (
          <p role="alert">
            {state.formError}
          </p>
        )}
        {state.message && (
          <p role="status">
            {state.message}
          </p>
        )}

        <button type="submit" disabled={pending} className="btn-main">
          {pending ? "Working…" : "Send reset link"}
        </button>
      </form>

      <p>
        <Link href="/sign-in">Back to sign in</Link>
      </p>
    </main>
  );
}
