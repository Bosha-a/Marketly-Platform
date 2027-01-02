import type { ReactNode } from "react";
import { SettingsNav } from "@/features/shell/SettingsNav";

export default function SettingsLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <SettingsNav />
      {children}
    </>
  );
}
