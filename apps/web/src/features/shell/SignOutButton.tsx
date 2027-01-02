"use client";

import { useQueryClient } from "@tanstack/react-query";
import React from "react";
import { signOut } from "@/app/(auth)/actions";

/** Clears this user's cached data first, so the next person to sign in never sees it. */
export function SignOutButton({ className = "" }: { className?: string }) {
  const queryClient = useQueryClient();
  return (
    <form action={signOut} onSubmit={() => queryClient.clear()}>
      <button type="submit" className={className}>
        Sign out
      </button>
    </form>
  );
}
