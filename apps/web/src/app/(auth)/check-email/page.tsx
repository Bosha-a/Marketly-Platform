import type { Metadata } from "next";
import Link from "next/link";
import { ResendConfirmationForm } from "./resend-form";

export const metadata: Metadata = { title: "Check your email" };

export default async function CheckEmailPage({
  searchParams,
}: {
  searchParams: Promise<{ email?: string }>;
}) {
  const params = await searchParams;
  const email = typeof params.email === "string" ? params.email : "";

  return (
    <main className="grid gap-4">
      <h1>Check your email</h1>
      <p>Check your email to confirm your account.</p>
      <ResendConfirmationForm email={email} />
      <p>
        <Link href="/sign-in">Back to sign in</Link>
      </p>
    </main>
  );
}
