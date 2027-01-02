"use client";

import Link from "next/link";
import { useActionState } from "react";
import { Field } from "@/components/Field";
import { signUp, type AuthActionState } from "../actions";

const initialState: AuthActionState = {};

export default function SignUpPage() {
  const [state, formAction, pending] = useActionState(signUp, initialState);

  return (
    <main className="grid gap-4">
      <h1>Create your account</h1>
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

        <Field
          id="password"
          label="Password"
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
          {pending ? "Working…" : "Sign up"}
        </button>
      </form>

      <p>
        Already have an account? <Link href="/sign-in">Sign in</Link>
      </p>
    </main>
  );
}
