"use client";

import { useActionState } from "react";
import { Field } from "@/components/Field";
import { resendConfirmation, type AuthActionState } from "../actions";

const initialState: AuthActionState = {};

export function ResendConfirmationForm({ email }: { email: string }) {
  const [state, formAction, pending] = useActionState(resendConfirmation, initialState);

  return (
    <form action={formAction} className="grid gap-4">
      {email ? (
        <input type="hidden" name="email" value={email} />
      ) : (
        <Field
          id="resend-email"
          label="Email"
          name="email"
          type="email"
          autoComplete="email"
          required
          dir="auto"
          error={state.fieldErrors?.email}
        />
      )}
      {email && state.fieldErrors?.email && <p role="alert">{state.fieldErrors.email}</p>}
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

      <button type="submit" disabled={pending}>
        {pending ? "Working…" : "Resend confirmation email"}
      </button>
    </form>
  );
}
