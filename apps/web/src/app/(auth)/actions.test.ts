import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

class RedirectSignal extends Error {
  constructor(public readonly location: string) {
    super(`NEXT_REDIRECT:${location}`);
  }
}

const redirectMock = vi.fn((location: string): never => {
  throw new RedirectSignal(location);
});

const authMock = {
  signUp: vi.fn(),
  signInWithPassword: vi.fn(),
  signOut: vi.fn(),
  resend: vi.fn(),
  getClaims: vi.fn(),
};

vi.mock("next/navigation", () => ({
  redirect: redirectMock,
}));

vi.mock("@/lib/supabase/server", () => ({
  createServerSupabase: vi.fn(async () => ({ auth: authMock })),
}));

function makeFormData(entries: Record<string, string>): FormData {
  const fd = new FormData();
  for (const [k, v] of Object.entries(entries)) {
    fd.set(k, v);
  }
  return fd;
}

describe("auth server actions", () => {
  const spies: Array<ReturnType<typeof vi.spyOn>> = [];

  beforeEach(() => {
    vi.clearAllMocks();
    spies.push(
      vi.spyOn(console, "log").mockImplementation(() => {}),
      vi.spyOn(console, "info").mockImplementation(() => {}),
      vi.spyOn(console, "warn").mockImplementation(() => {}),
      vi.spyOn(console, "error").mockImplementation(() => {}),
    );
  });

  afterEach(() => {
    for (const spy of spies.splice(0)) {
      spy.mockRestore();
    }
  });

  it("rejects short password on signUp without calling auth.signUp or logging password", async () => {
    const { signUp } = await import("./actions");
    const state = await signUp({}, makeFormData({ email: "user@example.com", password: "short" }));

    expect(state.fieldErrors?.password).toBe("Password must be at least 10 characters");
    expect(authMock.signUp).not.toHaveBeenCalled();
    for (const spy of spies) {
      expect(JSON.stringify(spy.mock.calls)).not.toContain("short");
    }
  });

  it("redirects to /check-email for both new and existing accounts on signUp", async () => {
    const { signUp } = await import("./actions");
    const secretPw = "SuperSecret123!";

    authMock.signUp.mockResolvedValueOnce({
      data: { user: { id: "1", identities: [{ id: "id-1" }] } },
      error: null,
    });
    await expect(
      signUp({}, makeFormData({ email: "new@example.com", password: secretPw })),
    ).rejects.toMatchObject({ location: "/check-email?email=new%40example.com" });

    authMock.signUp.mockResolvedValueOnce({
      data: { user: null },
      error: { code: "user_already_exists", message: "User already registered", status: 422 },
    });
    await expect(
      signUp({}, makeFormData({ email: "existing@example.com", password: secretPw })),
    ).rejects.toMatchObject({ location: "/check-email?email=existing%40example.com" });

    for (const spy of spies) {
      expect(JSON.stringify(spy.mock.calls)).not.toContain(secretPw);
    }
  });

  it("maps unconfirmed, invalid credentials, and 429 on signIn without logging password", async () => {
    const { signIn } = await import("./actions");
    const secretPw = "WrongPassword999!";

    authMock.signInWithPassword.mockResolvedValueOnce({
      data: { user: null, session: null },
      error: { code: "email_not_confirmed", message: "Email not confirmed", status: 400 },
    });
    const unconfirmed = await signIn(
      {},
      makeFormData({ email: "u@example.com", password: secretPw, next: "/library" }),
    );
    expect(unconfirmed.formError).toBe("Confirm your email first. We can resend the link.");

    authMock.signInWithPassword.mockResolvedValueOnce({
      data: { user: null, session: null },
      error: { code: "invalid_credentials", message: "Invalid login credentials", status: 400 },
    });
    const badCreds = await signIn(
      {},
      makeFormData({ email: "u@example.com", password: secretPw, next: "/library" }),
    );
    expect(badCreds.formError).toBe("Email or password is incorrect.");

    authMock.signInWithPassword.mockResolvedValueOnce({
      data: { user: null, session: null },
      error: { code: "over_request_rate_limit", message: "Rate limit", status: 429 },
    });
    const limited = await signIn(
      {},
      makeFormData({ email: "u@example.com", password: secretPw, next: "/library" }),
    );
    expect(limited.formError).toBe("Too many attempts. Try again in a few minutes.");

    for (const spy of spies) {
      expect(JSON.stringify(spy.mock.calls)).not.toContain(secretPw);
    }
  });

  it("redirects signIn through safeNext and signs out locally", async () => {
    const { signIn, signOut } = await import("./actions");

    authMock.signInWithPassword.mockResolvedValueOnce({
      data: { user: { id: "u1" }, session: {} },
      error: null,
    });
    await expect(
      signIn({}, makeFormData({ email: "u@example.com", password: "ValidPassword1!", next: "/library?tab=1" })),
    ).rejects.toMatchObject({ location: "/library?tab=1" });

    authMock.signInWithPassword.mockResolvedValueOnce({
      data: { user: { id: "u1" }, session: {} },
      error: null,
    });
    await expect(
      signIn({}, makeFormData({ email: "u@example.com", password: "ValidPassword1!", next: "//evil.example" })),
    ).rejects.toMatchObject({ location: "/" });

    authMock.signOut.mockResolvedValueOnce({ error: null });
    await expect(signOut()).rejects.toMatchObject({ location: "/sign-in" });
    expect(authMock.signOut).toHaveBeenCalledWith({ scope: "local" });
  });

  it("returns a retryable error on signUp transport failure instead of claiming an email was sent", async () => {
    const { signUp } = await import("./actions");
    authMock.signUp.mockResolvedValueOnce({
      error: { name: "AuthRetryableFetchError", status: 0, message: "fetch failed" },
    });

    const state = await signUp(
      {},
      makeFormData({ email: "user@example.com", password: "ValidPassword1!" }),
    );
    expect(state.formError).toBe("We couldn't reach the sign-up service. Try again.");
    expect(redirectMock).not.toHaveBeenCalled();
  });

  it("tells the user when sign-out fails instead of showing the signed-out page", async () => {
    const { signOut } = await import("./actions");
    authMock.signOut.mockResolvedValueOnce({ error: { code: "unexpected_failure" } });
    authMock.getClaims.mockResolvedValueOnce({ data: { claims: { sub: "u1" } } });

    await expect(signOut()).rejects.toMatchObject({
      location: "/settings/account?message=Sign-out%20failed.%20Try%20again.",
    });
  });

  it("sends the revocation warning to a public page when the local session is already gone", async () => {
    const { signOut } = await import("./actions");
    authMock.signOut.mockResolvedValueOnce({ error: { code: "unexpected_failure" } });
    authMock.getClaims.mockResolvedValueOnce({ data: null });

    await expect(signOut()).rejects.toMatchObject({
      location: expect.stringMatching(/^\/sign-in\?message=/),
    });
  });
});
