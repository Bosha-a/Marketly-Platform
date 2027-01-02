import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { AppShell } from "@/features/shell/AppShell";
import { QueryProvider } from "@/lib/query";
import { createServerSupabase } from "@/lib/supabase/server";
import { parseTheme, THEME_COOKIE } from "@/lib/theme";

export default async function AppLayout({ children }: { children: ReactNode }) {
  const supabase = await createServerSupabase();
  const { data } = await supabase.auth.getClaims();
  // The middleware already guards these routes; this is the second check (FR-001).
  if (!data?.claims) {
    redirect("/sign-in");
  }
  const email = typeof data.claims.email === "string" ? data.claims.email : null;
  const theme = parseTheme((await cookies()).get(THEME_COOKIE)?.value);

  return (
    <QueryProvider>
      <AppShell email={email} theme={theme}>
        {children}
      </AppShell>
    </QueryProvider>
  );
}
