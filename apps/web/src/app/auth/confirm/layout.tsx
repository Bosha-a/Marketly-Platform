import { cookies } from "next/headers";
import type { ReactNode } from "react";
import { AuthFrame } from "@/features/shell/AuthFrame";
import { parseTheme, THEME_COOKIE } from "@/lib/theme";

export default async function AuthConfirmLayout({ children }: { children: ReactNode }) {
  const theme = parseTheme((await cookies()).get(THEME_COOKIE)?.value);
  return <AuthFrame theme={theme}>{children}</AuthFrame>;
}
