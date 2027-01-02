import type { Metadata } from "next";
import type { ReactNode } from "react";

// The page is a client component, which can't set its own title.
export const metadata: Metadata = { title: "Create your account" };

export default function Layout({ children }: { children: ReactNode }) {
  return children;
}
