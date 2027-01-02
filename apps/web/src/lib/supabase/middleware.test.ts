import { NextRequest } from "next/server";
import { describe, expect, it, vi } from "vitest";

type CookieMethods = {
  setAll: (
    cookies: Array<{ name: string; value: string; options: Record<string, unknown> }>,
    headers: Record<string, string>,
  ) => void;
};

let captured: CookieMethods | undefined;

vi.mock("@supabase/ssr", () => ({
  createServerClient: vi.fn((_url: string, _key: string, opts: { cookies: CookieMethods }) => {
    captured = opts.cookies;
    return {
      auth: {
        getClaims: vi.fn(async () => {
          captured?.setAll([{ name: "sb-test-auth-token", value: "new", options: {} }], {
            "Cache-Control": "private, no-cache, no-store, must-revalidate, max-age=0",
            Expires: "0",
          });
          return { data: { claims: { sub: "user-1" } } };
        }),
      },
    };
  }),
}));

vi.mock("@/lib/env", () => ({
  getPublicEnv: () => ({
    NEXT_PUBLIC_SUPABASE_URL: "http://127.0.0.1:54321",
    NEXT_PUBLIC_SUPABASE_ANON_KEY: "anon",
    NEXT_PUBLIC_API_URL: "http://127.0.0.1:8000",
  }),
}));

describe("updateSession", () => {
  it("applies the SDK's no-store headers to the rebuilt response with the cookies", async () => {
    const { updateSession } = await import("./middleware");

    const { response, claims } = await updateSession(
      new NextRequest("http://127.0.0.1:3000/library"),
    );

    expect(claims).toEqual({ sub: "user-1" });
    expect(response.cookies.get("sb-test-auth-token")?.value).toBe("new");
    expect(response.headers.get("cache-control")).toContain("no-store");
    expect(response.headers.get("expires")).toBe("0");
  });

  it("keeps the nonce for the page after the session is refreshed", async () => {
    const { updateSession } = await import("./middleware");
    const request = new NextRequest("http://127.0.0.1:3000/library");
    request.headers.set("x-nonce", "nonce-1");

    const { response } = await updateSession(request);

    expect(response.headers.get("x-middleware-request-x-nonce")).toBe("nonce-1");
  });
});
