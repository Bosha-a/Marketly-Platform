import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { createServerSupabase } from "@/lib/supabase/server";
import { ResetPasswordForm } from "./reset-password-form";

export const metadata: Metadata = { title: "Set a new password" };

export default async function ResetPasswordPage() {
  const supabase = await createServerSupabase();
  const { data } = await supabase.auth.getClaims();

  if (!data?.claims) {
    redirect("/forgot-password");
  }

  return <ResetPasswordForm subject={data.claims.sub} email={data.claims.email ?? null} />;
}
