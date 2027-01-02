// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

class RedirectSignal extends Error {
  constructor(public readonly location: string) {
    super(`NEXT_REDIRECT:${location}`);
  }
}
const cookieClient = { verifyOtp: vi.fn() };
const sessionless = { verifyOtp: vi.fn(), signOut: vi.fn() };

vi.mock("next/navigation", () => ({
  redirect: (location: string): never => {
    throw new RedirectSignal(location);
  },
}));
vi.mock("@/lib/supabase/server", () => ({
  createServerSupabase: vi.fn(async () => ({ auth: cookieClient })),
  createSessionlessSupabase: vi.fn(() => ({ auth: sessionless })),
}));

function form(entries: Record<string, string>): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(entries)) data.set(key, value);
  return data;
}

describe("/auth/confirm", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows a button and does not use the link when the page opens", async () => {
    const { default: ConfirmPage } = await import("./page");
    render(
      await ConfirmPage({ searchParams: Promise.resolve({ token_hash: "abc", type: "email" }) }),
    );
    expect(screen.getByRole("button", { name: "Confirm email" })).toBeInTheDocument();
    expect(sessionless.verifyOtp).not.toHaveBeenCalled();
    expect(cookieClient.verifyOtp).not.toHaveBeenCalled();
  });

  it("refuses a missing token or an unsupported type", async () => {
    const { default: ConfirmPage } = await import("./page");
    const { confirmLink } = await import("./actions");
    const invalid = { location: "/auth/error?reason=link_invalid" };
    await expect(
      ConfirmPage({ searchParams: Promise.resolve({ type: "email" }) }),
    ).rejects.toMatchObject(invalid);
    await expect(confirmLink(form({ token_hash: "abc", type: "sms" }))).rejects.toMatchObject(
      invalid,
    );
    expect(sessionless.verifyOtp).not.toHaveBeenCalled();
  });

  it("confirms an email without signing this browser in", async () => {
    const { confirmLink } = await import("./actions");
    sessionless.verifyOtp.mockResolvedValueOnce({ error: null });
    await expect(confirmLink(form({ token_hash: "abc", type: "email" }))).rejects.toMatchObject({
      location: "/sign-in?message=Email%20confirmed.%20Sign%20in%20to%20continue.",
    });
    expect(sessionless.verifyOtp).toHaveBeenCalledWith({ type: "email", token_hash: "abc" });
    expect(sessionless.signOut).toHaveBeenCalledWith({ scope: "local" });
    expect(cookieClient.verifyOtp).not.toHaveBeenCalled();
  });

  it("signs in only for a password reset, and always goes to the reset page", async () => {
    const { confirmLink } = await import("./actions");
    cookieClient.verifyOtp.mockResolvedValueOnce({ error: null });
    await expect(
      confirmLink(form({ token_hash: "abc", type: "recovery", next: "//evil.example" })),
    ).rejects.toMatchObject({ location: "/reset-password" });
  });

  it.each(["email", "recovery"])("sends an expired %s link to the error page", async (type) => {
    const { confirmLink } = await import("./actions");
    const client = type === "email" ? sessionless : cookieClient;
    client.verifyOtp.mockResolvedValueOnce({ error: { message: "expired" } });
    await expect(confirmLink(form({ token_hash: "bad", type }))).rejects.toMatchObject({
      location: `/auth/error?reason=link_invalid&type=${type}`,
    });
  });
});
