import { NextRequest, NextResponse } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const updateSessionMock = vi.fn();

vi.mock("@/lib/supabase/middleware", () => ({
  updateSession: updateSessionMock,
}));

vi.mock("@/lib/env", () => ({
  getPublicEnv: () => ({
    NEXT_PUBLIC_SUPABASE_URL: "http://127.0.0.1:54321",
    NEXT_PUBLIC_SUPABASE_ANON_KEY: "anon",
    NEXT_PUBLIC_API_URL: "http://127.0.0.1:8000",
  }),
}));

describe("auth middleware", () => {
  beforeEach(() => {
    updateSessionMock.mockReset();
  });

  it("redirects signed-out visitors on protected routes with 307 and encoded next", async () => {
    updateSessionMock.mockResolvedValue({
      response: NextResponse.next(),
      claims: null,
    });
    const { middleware } = await import("./middleware");

    const res = await middleware(new NextRequest("http://127.0.0.1:3000/library"));
    expect(res.status).toBe(307);
    const location = new URL(res.headers.get("location")!);
    expect(`${location.pathname}${location.search}`).toBe("/sign-in?next=%2Flibrary");
  });

  it.each([
    "/sign-in",
    "/sign-up",
    "/check-email",
    "/forgot-password",
    "/auth/confirm",
    "/reset-password",
  ])("allows signed-out visitor through public route %s", async (path) => {
    const baseResponse = NextResponse.next();
    updateSessionMock.mockResolvedValue({
      response: baseResponse,
      claims: null,
    });
    const { middleware } = await import("./middleware");

    const res = await middleware(new NextRequest(`http://127.0.0.1:3000${path}`));
    expect(res.status).toBe(200);
  });

  it("allows signed-in visitors through protected routes and preserves refreshed cookies", async () => {
    const baseResponse = NextResponse.next();
    baseResponse.cookies.set("sb-test-auth-token", "refreshed-cookie");
    updateSessionMock.mockResolvedValue({
      response: baseResponse,
      claims: { sub: "user-123" },
    });
    const { middleware } = await import("./middleware");

    const res = await middleware(new NextRequest("http://127.0.0.1:3000/library"));
    expect(res.status).toBe(200);
    expect(res.cookies.get("sb-test-auth-token")?.value).toBe("refreshed-cookie");
  });

  it("keeps Supabase cookie updates (e.g. a cleared session) on the sign-in redirect", async () => {
    const baseResponse = NextResponse.next();
    baseResponse.cookies.set("sb-test-auth-token", "", { maxAge: 0 });
    updateSessionMock.mockResolvedValue({ response: baseResponse, claims: null });
    const { middleware } = await import("./middleware");

    const res = await middleware(new NextRequest("http://127.0.0.1:3000/library"));
    expect(res.status).toBe(307);
    const cleared = res.cookies.get("sb-test-auth-token");
    expect(cleared?.value).toBe("");
    expect(cleared?.maxAge).toBe(0);
  });

  it("sends a new nonce policy on pages and on the sign-in redirect", async () => {
    const { middleware } = await import("./middleware");
    const policies: string[] = [];
    for (const claims of [{ sub: "user-123" }, null]) {
      updateSessionMock.mockResolvedValue({ response: NextResponse.next(), claims });
      const request = new NextRequest("http://127.0.0.1:3000/library", {
        headers: { "x-nonce": "chosen-by-the-client" },
      });
      const res = await middleware(request);
      const nonce = request.headers.get("x-nonce")!;
      const policy = res.headers.get("content-security-policy")!;
      expect(nonce).not.toBe("chosen-by-the-client");
      expect(policy).toContain(`'nonce-${nonce}'`);
      expect(request.headers.get("content-security-policy")).toBe(policy);
      policies.push(policy);
    }
    expect(policies[0]).not.toBe(policies[1]);
  });
});
