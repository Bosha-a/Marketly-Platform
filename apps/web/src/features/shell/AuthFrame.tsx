import React, { type ReactNode } from "react";
import type { Theme } from "@/lib/theme";
import { Logo } from "./Logo";
import { ThemeToggle } from "./ThemeToggle";

/** Signed-out pages: the form on one side and, on wide screens, an example brief on the other. */
export function AuthFrame({ theme, children }: { theme: Theme | null; children: ReactNode }) {
  return (
    <div className="grid min-h-dvh bg-surface shell:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <div className="relative grid content-start px-4 py-6 shell:content-center shell:px-12">
        <div className="absolute right-4 top-6">
          <ThemeToggle initialTheme={theme} />
        </div>
        <div className="grid w-full max-w-sm gap-8 shell:mx-auto">
          <Logo />
          <div className="grid gap-4">{children}</div>
        </div>
      </div>
      <div
        aria-hidden="true"
        className="hidden place-items-center bg-[#1e0a3d] px-12 shell:grid"
      >
        <p className="bubble max-w-lg text-2xl leading-10">
          Our winter blend is back on Sunday. Invite people to taste it before it sells out.
        </p>
      </div>
    </div>
  );
}
