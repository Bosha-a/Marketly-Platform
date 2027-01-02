"use client";

import Link from "next/link";
import React, { useEffect, useRef, useState } from "react";
import { UserIcon } from "./icons";
import { SignOutButton } from "./SignOutButton";

export function ProfileMenu({ email }: { email: string | null }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    function closeIfOutside(event: Event) {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    document.addEventListener("pointerdown", closeIfOutside);
    document.addEventListener("focusin", closeIfOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeIfOutside);
      document.removeEventListener("focusin", closeIfOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        className="btn-icon rounded-full"
        aria-label="Profile"
        aria-expanded={open}
        aria-controls="profile-menu"
        onClick={() => setOpen((current) => !current)}
      >
        <UserIcon />
      </button>
      <div
        id="profile-menu"
        hidden={!open}
        className="absolute right-0 top-full z-10 mt-2 w-64 rounded-lg border border-control bg-surface p-2"
      >
        {email && (
          <p className="border-b border-line px-3 pb-2 pt-1 text-sm text-ink-soft">{email}</p>
        )}
        <Link
          href="/settings/api-keys"
          className="nav-link mt-1"
          onClick={() => setOpen(false)}
        >
          Settings
        </Link>
        <SignOutButton className="btn-quiet w-full justify-start px-3 text-ink-soft" />
      </div>
    </div>
  );
}
