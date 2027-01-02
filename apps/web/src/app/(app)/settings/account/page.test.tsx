// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const constants = vi.hoisted(() => ({ SUPPORT_EMAIL: null as string | null }));

vi.mock("@/lib/constants", () => constants);
vi.mock("@/app/(auth)/actions", () => ({ signOut: vi.fn() }));
vi.mock("@/lib/supabase/server", () => ({
  createServerSupabase: async () => ({
    auth: { getClaims: async () => ({ data: { claims: { email: "user@example.com" } } }) },
  }),
}));

const { default: AccountPage } = await import("./page");

async function renderPage(message?: string) {
  const page = await AccountPage({ searchParams: Promise.resolve({ message }) });
  render(<QueryClientProvider client={new QueryClient()}>{page}</QueryClientProvider>);
}

describe("AccountPage", () => {
  afterEach(() => {
    cleanup();
    constants.SUPPORT_EMAIL = null;
  });

  it("shows the email and sign-out, without a deletion contact until one is set", async () => {
    await renderPage();
    expect(screen.getByText("user@example.com")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
    expect(screen.queryByText(/delete your account/i)).toBeNull();
  });

  it("shows the deletion contact once it is set", async () => {
    constants.SUPPORT_EMAIL = "help@example.com";
    await renderPage();
    expect(screen.getByRole("link", { name: "help@example.com" })).toBeTruthy();
  });

  it("shows only known notices", async () => {
    await renderPage("Sign-out failed. Try again.");
    expect(screen.getByRole("status").textContent).toBe("Sign-out failed. Try again.");
    cleanup();
    await renderPage("Call this number");
    expect(screen.queryByRole("status")).toBeNull();
  });
});
