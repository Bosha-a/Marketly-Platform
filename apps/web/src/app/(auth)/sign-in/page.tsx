import type { Metadata } from "next";
import { safeNext } from "@/lib/auth/safe-next";
import { SignInForm } from "./sign-in-form";

// Only these fixed strings are ever shown, so the query string cannot inject text.
const NOTICES = new Set([
  "Signed out here, but the server session may still be active.",
  "Email confirmed. Sign in to continue.",
  "Your password was updated. Sign in with it.",
]);

export const metadata: Metadata = { title: "Sign in" };

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string; message?: string }>;
}) {
  const params = await searchParams;
  const next = safeNext(typeof params.next === "string" ? params.next : null);
  const notice =
    params.message && NOTICES.has(params.message) ? params.message : null;
  return (
    <>
      {notice && <p role="status">{notice}</p>}
      <SignInForm next={next} />
    </>
  );
}
