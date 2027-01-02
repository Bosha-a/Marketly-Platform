import type { Metadata } from "next";
import { SignOutButton } from "@/features/shell/SignOutButton";
import { SUPPORT_EMAIL } from "@/lib/constants";
import { createServerSupabase } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Account" };

// Only these fixed strings are ever shown, so the query string cannot inject text.
const NOTICES = new Set(["Your password was updated.", "Sign-out failed. Try again."]);

export default async function AccountPage({
  searchParams,
}: {
  searchParams: Promise<{ message?: string }>;
}) {
  const supabase = await createServerSupabase();
  const { data } = await supabase.auth.getClaims();
  const email = typeof data?.claims?.email === "string" ? data.claims.email : null;
  const { message } = await searchParams;
  const notice = message && NOTICES.has(message) ? message : null;

  return (
    <div className="grid max-w-xl justify-items-start gap-6">
      <h1>Account</h1>
      {notice && (
        <p role="status" className="rounded-lg bg-info-bg px-4 py-3 text-info">
          {notice}
        </p>
      )}
      <dl>
        <dt className="font-semibold">Email</dt>
        <dd className="break-words">{email ?? "Not available"}</dd>
      </dl>
      <SignOutButton />
      {SUPPORT_EMAIL && (
        <section className="grid gap-1 border-t border-line pt-6">
          <h2>Delete your account</h2>
          <p>
            To delete your account, email <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>{" "}
            from this account&apos;s address.
          </p>
        </section>
      )}
    </div>
  );
}
