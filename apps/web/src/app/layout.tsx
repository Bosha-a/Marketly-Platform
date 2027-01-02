import type { Metadata } from "next";
import { cookies } from "next/headers";
import type { ReactNode } from "react";
import { parseTheme, THEME_COOKIE } from "@/lib/theme";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Marketly", template: "%s | Marketly" },
  description: "Write a brief and get a social post in your brand.",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  // Reading a cookie also makes every page render per request, which the CSP nonce needs.
  const theme = parseTheme((await cookies()).get(THEME_COOKIE)?.value);
  return (
    <html lang="en" data-theme={theme ?? undefined}>
      <body>{children}</body>
    </html>
  );
}
