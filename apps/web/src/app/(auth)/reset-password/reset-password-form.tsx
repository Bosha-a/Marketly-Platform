"use client";

import { useActionState } from "react";
import { Field } from "@/components/Field";
import { updatePassword, type AuthActionState } from "../actions";

const initialState: AuthActionState = {};

export function ResetPasswordForm({
  subject,
  email,
}: {
  subject: string;
  email: string | null;
}) {
  const [state, formAction, pending] = useActionState(updatePassword, initialState);

  return (
    <main className="grid gap-4">
      <h1>Set a new password</h1>
      {email && (
        <p className="break-words">
          For the account <strong>{email}</strong>. If that isn&apos;t yours, close this page.
        </p>
      )}
      <form action={formAction} className="grid gap-4" noValidate>
        <input type="hidden" name="subject" value={subject} />
        <Field
          id="password"
          label="New password"
          name="password"
          type="password"
          autoComplete="new-password"
          required
          error={state.fieldErrors?.password}
        />
        {state.formError && (
          <p role="alert">
            {state.formError}
          </p>
        )}

        <button type="submit" disabled={pending} className="btn-main">
          {pending ? "Working…" : "Update password"}
        </button>
      </form>
    </main>
  );
}
