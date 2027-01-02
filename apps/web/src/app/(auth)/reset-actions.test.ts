import { beforeEach, describe, expect, it, vi } from "vitest";

class RedirectSignal extends Error {
  constructor(public readonly location: string) {
    super(`NEXT_REDIRECT:${location}`);
  }
}

const redirectMock = vi.fn((location: string): never => {
  throw new RedirectSignal(location);
});

const authMock = {
  resetPasswordForEmail: vi.fn(),
  getClaims: vi.fn(),
  updateUser: vi.fn(),
  signOut: vi.fn(),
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

describe("password reset server actions", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("returns identical message for known, unknown, and Auth-error reset requests", async () => {
    const { requestPasswordReset } = await import("./actions");
    const expected = "If an account exists for that email, we sent a reset link.";

    authMock.resetPasswordForEmail.mockResolvedValueOnce({ error: null });
    const known = await requestPasswordReset({}, makeFormData({ email: "known@example.com" }));
    expect(known.message).toBe(expected);

    authMock.resetPasswordForEmail.mockResolvedValueOnce({ error: null });
    const unknown = await requestPasswordReset({}, makeFormData({ email: "unknown@example.com" }));
    expect(unknown.message).toBe(expected);

    authMock.resetPasswordForEmail.mockResolvedValueOnce({
      error: { code: "unexpected_failure", message: "SMTP error" },
    });
    const errored = await requestPasswordReset({}, makeFormData({ email: "err@example.com" }));
    expect(errored.message).toBe(expected);

    expect(authMock.resetPasswordForEmail).toHaveBeenCalledTimes(3);
  });

  it("returns field error for invalid email without calling Auth", async () => {
    const { requestPasswordReset } = await import("./actions");
    const res = await requestPasswordReset({}, makeFormData({ email: "not-an-email" }));

    expect(res.fieldErrors?.email).toBe("Enter a valid email address");
    expect(authMock.resetPasswordForEmail).not.toHaveBeenCalled();
  });

  it("rejects short password on updatePassword without calling updateUser", async () => {
    const { updatePassword } = await import("./actions");
    authMock.getClaims.mockResolvedValueOnce({ data: { claims: { sub: "user-1" } } });

    const res = await updatePassword({}, makeFormData({ password: "short", subject: "user-1" }));
    expect(res.fieldErrors?.password).toBe("Password must be at least 10 characters");
    expect(authMock.updateUser).not.toHaveBeenCalled();
  });

  it("calls updateUser and ends the session and asks for a new sign-in on valid password", async () => {
    const { updatePassword } = await import("./actions");
    authMock.getClaims.mockResolvedValueOnce({ data: { claims: { sub: "user-1" } } });
    authMock.updateUser.mockResolvedValueOnce({ error: null });

    await expect(
      updatePassword({}, makeFormData({ password: "NewValidPassword1!", subject: "user-1" })),
    ).rejects.toMatchObject({
      location: "/sign-in?message=Your%20password%20was%20updated.%20Sign%20in%20with%20it.",
    });
    expect(authMock.updateUser).toHaveBeenCalledWith({ password: "NewValidPassword1!" });
    expect(authMock.signOut).toHaveBeenCalledWith({ scope: "local" });
  });

  it("redirects to /forgot-password when there is no recovery session", async () => {
    const { updatePassword } = await import("./actions");
    authMock.getClaims.mockResolvedValueOnce({ data: { claims: null } });

    await expect(
      updatePassword({}, makeFormData({ password: "NewValidPassword1!" })),
    ).rejects.toMatchObject({
      location: "/forgot-password",
    });
    expect(authMock.updateUser).not.toHaveBeenCalled();
  });

  it("refuses to update when the session was replaced since the reset form was opened", async () => {
    const { updatePassword } = await import("./actions");
    authMock.getClaims.mockResolvedValueOnce({ data: { claims: { sub: "user-b" } } });

    const res = await updatePassword(
      {},
      makeFormData({ password: "NewValidPassword1!", subject: "user-a" }),
    );
    expect(res.formError).toBe("Your session changed. Open the reset link from your email again.");
    expect(authMock.updateUser).not.toHaveBeenCalled();
  });
});
