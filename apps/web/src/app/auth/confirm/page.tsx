import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { confirmLink } from "./actions";

export const metadata: Metadata = { title: "Confirm it's you" };

/**
 * Opening an emailed link only shows this page; nothing is used until the button is pressed. So a
 * mail scanner can't use the link up, and a link can't change who is signed in by itself.
 */
export default async function ConfirmPage({
  searchParams,
}: {
  searchParams: Promise<{ token_hash?: string | string[]; type?: string | string[] }>;
}) {
  const { token_hash: tokenHash, type } = await searchParams;
  if (typeof tokenHash !== "string" || !tokenHash || (type !== "email" && type !== "recovery")) {
    redirect("/auth/error?reason=link_invalid");
  }
  const isRecovery = type === "recovery";

  return (
    <main className="grid gap-4">
      <h1>{isRecovery ? "Reset your password" : "Confirm your email"}</h1>
      <p>
        {isRecovery
          ? "Continue only if you asked to reset your password."
          : "Continue only if you created this account."}
      </p>
      <form action={confirmLink}>
        <input type="hidden" name="token_hash" value={tokenHash} />
        <input type="hidden" name="type" value={type} />
        <button type="submit" className="btn-main">
          {isRecovery ? "Continue" : "Confirm email"}
        </button>
      </form>
    </main>
  );
}
