"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import React, { createContext, useContext, useState, type ReactNode } from "react";
import type { Theme } from "@/lib/theme";
import { PlusIcon } from "./icons";
import { Logo } from "./Logo";
import { ProfileMenu } from "./ProfileMenu";
import { RecentPosts } from "./RecentPosts";
import { ThemeToggle } from "./ThemeToggle";

// Only sections whose pages exist. Brand Kits joins with feature 008's screens.
const SECTIONS = [
  { href: "/generate", label: "Generate" },
  { href: "/library", label: "Library" },
];

const NewPostContext = createContext(0);

/** Changes each time the user presses "New post"; use it as a key to start with an empty form. */
export function useNewPostKey(): number {
  return useContext(NewPostContext);
}

export interface AppShellProps {
  email: string | null;
  theme: Theme | null;
  children: ReactNode;
}

export function AppShell({ email, theme, children }: AppShellProps) {
  const pathname = usePathname() ?? "";
  const [newPostKey, setNewPostKey] = useState(0);

  return (
    <NewPostContext.Provider value={newPostKey}>
      <a
        href="#content"
        className="btn sr-only z-20 focus:not-sr-only focus:absolute focus:left-4 focus:top-4"
      >
        Skip to content
      </a>
      <div className="relative min-h-dvh shell:grid shell:grid-cols-[14rem_minmax(0,1fr)]">
        <div className="border-b border-line bg-surface px-4 pt-3 shell:sticky shell:top-0 shell:flex shell:h-dvh shell:flex-col shell:gap-6 shell:border-b-0 shell:border-r shell:py-6">
          <div className="flex items-center gap-3 shell:flex-col shell:items-stretch shell:gap-6">
            <Link href="/generate" className="self-start" aria-label="Marketly, go to Generate">
              <Image
                className="shell:hidden"
                src="/brand/icon.svg"
                alt=""
                width={40}
                height={40}
                unoptimized
                priority
              />
              <Logo className="hidden shell:block" />
            </Link>
            <Link
              href="/generate"
              className="btn-main"
              onClick={() => setNewPostKey((current) => current + 1)}
            >
              <PlusIcon />
              New post
            </Link>
          </div>
          <nav aria-label="Main" className="mt-2 shell:mt-0">
            <ul className="flex gap-1 pb-2 shell:flex-col shell:pb-0">
              {SECTIONS.map(({ href, label }) => {
                const current = pathname === href || pathname.startsWith(`${href}/`);
                return (
                  <li key={href}>
                    <Link
                      href={href}
                      className="nav-link"
                      aria-current={pathname === href ? "page" : current ? "true" : undefined}
                    >
                      {label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
          <div className="hidden min-h-0 shell:flex shell:flex-col">
            <RecentPosts />
          </div>
        </div>
        <div className="min-w-0">
          <div className="absolute right-4 top-3 flex gap-1 shell:static shell:justify-end shell:gap-2 shell:px-12 shell:pt-6">
            <ThemeToggle initialTheme={theme} />
            <ProfileMenu email={email} />
          </div>
          <main
            id="content"
            tabIndex={-1}
            className="mx-auto max-w-[76rem] px-4 pb-16 pt-6 outline-none shell:px-12 shell:pt-2"
          >
            {children}
          </main>
        </div>
      </div>
    </NewPostContext.Provider>
  );
}
