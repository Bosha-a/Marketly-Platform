import type { Metadata } from "next";
import Link from "next/link";
import { ResendConfirmationForm } from "../../(auth)/check-email/resend-form";

export const metadata: Metadata = { title: "Link expired" };

export default async function AuthErrorPage({
  searchParams,
}: {
  searchParams: Promise<{ type?: string }>;
}) {
  const params = await searchParams;
  const isRecovery = params.type === "recovery";

  return (
    <main className="grid gap-4">
      <h1>Link expired or already used</h1>
      <p>This link has expired or was already used.</p>

      {isRecovery ? (
        <p>
          <Link href="/forgot-password">Request a new password reset link</Link>
        </p>
      ) : (
        <ResendConfirmationForm email="" />
      )}

      <p>
        <Link href="/sign-in">Back to sign in</Link>
      </p>
    </main>
  );
}
