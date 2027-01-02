"use server";

import { redirect } from "next/navigation";
import { createServerSupabase, createSessionlessSupabase } from "@/lib/supabase/server";

/** Use an emailed link. Only a password reset signs the browser in, to set the new password. */
export async function confirmLink(formData: FormData): Promise<never> {
  const tokenHash = formData.get("token_hash");
  const type = formData.get("type");
  if (typeof tokenHash !== "string" || !tokenHash || (type !== "email" && type !== "recovery")) {
    redirect("/auth/error?reason=link_invalid");
  }

  if (type === "recovery") {
    const supabase = await createServerSupabase();
    const { error } = await supabase.auth.verifyOtp({ type, token_hash: tokenHash });
    redirect(error ? "/auth/error?reason=link_invalid&type=recovery" : "/reset-password");
  }

  // Confirm without touching this browser's session: otherwise a link from someone else would
  // sign the visitor in to that person's account.
  const supabase = createSessionlessSupabase();
  const { error } = await supabase.auth.verifyOtp({ type, token_hash: tokenHash });
  if (error) {
    redirect("/auth/error?reason=link_invalid&type=email");
  }
  await supabase.auth.signOut({ scope: "local" });
  redirect("/sign-in?message=Email%20confirmed.%20Sign%20in%20to%20continue.");
}
