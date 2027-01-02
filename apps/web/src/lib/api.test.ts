import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const getSessionMock = vi.fn();
const refreshSessionMock = vi.fn();
const assignMock = vi.fn();

vi.mock("@/lib/supabase/browser", () => ({
  createBrowserSupabase: () => ({
    auth: {
      getSession: getSessionMock,
      refreshSession: refreshSessionMock,
    },
  }),
}));

describe("web API client and session token helper", () => {
  const originalWindow = globalThis.window;
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.resetModules();
    process.env.NEXT_PUBLIC_SUPABASE_URL = "http://127.0.0.1:54321";
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY = "anon-key";
    process.env.NEXT_PUBLIC_API_URL = "http://127.0.0.1:8000";

    Object.defineProperty(globalThis, "window", {
      value: {
        location: {
          pathname: "/settings",
          search: "",
          assign: assignMock,
        },
      },
      configurable: true,
    });
  });

  afterEach(() => {
    Object.defineProperty(globalThis, "window", {
      value: originalWindow,
      configurable: true,
    });
    globalThis.fetch = originalFetch;
  });

  it("returns fresh access token without refreshing", async () => {
    const now = Math.floor(Date.now() / 1000);
    getSessionMock.mockResolvedValueOnce({
      data: { session: { access_token: "fresh-token", expires_at: now + 300 } },
    });

    const { getAccessToken } = await import("./api");
    const token = await getAccessToken();

    expect(token).toBe("fresh-token");
    expect(refreshSessionMock).not.toHaveBeenCalled();
    expect(assignMock).not.toHaveBeenCalled();
  });

  it("refreshes expiring token within 60 seconds", async () => {
    const now = Math.floor(Date.now() / 1000);
    getSessionMock.mockResolvedValueOnce({
      data: { session: { access_token: "old-token", expires_at: now + 30 } },
    });
    refreshSessionMock.mockResolvedValueOnce({
      data: { session: { access_token: "new-token", expires_at: now + 3600 } },
      error: null,
    });

    const { getAccessToken } = await import("./api");
    const token = await getAccessToken();

    expect(refreshSessionMock).toHaveBeenCalledTimes(1);
    expect(token).toBe("new-token");
  });

  it("returns null and redirects to sign-in when signed out", async () => {
    getSessionMock.mockResolvedValueOnce({ data: { session: null } });

    const { getAccessToken } = await import("./api");
    const token = await getAccessToken();

    expect(token).toBeNull();
    expect(assignMock).toHaveBeenCalledWith("/sign-in?next=%2Fsettings");
  });

  it("redirects to sign-in on 401 auth.token_expired API response", async () => {
    const now = Math.floor(Date.now() / 1000);
    getSessionMock.mockResolvedValue({
      data: { session: { access_token: "expired-on-server", expires_at: now + 300 } },
    });
    globalThis.fetch = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            error: {
              code: "auth.token_expired",
              message: "Your session has expired. Sign in again.",
              details: {},
              request_id: "6f1c1a8e-3f0e-4c38-9a0e-2a8f4b1d9c11",
            },
          }),
          { status: 401, headers: { "Content-Type": "application/json" } },
        ),
    ) as typeof fetch;

    const { api } = await import("./api");
    await api.GET("/api/v1/me");

    expect(assignMock).toHaveBeenCalledWith("/sign-in?next=%2Fsettings");
  });

  it("refreshAccessToken returns the new token, or null without redirecting so the caller decides", async () => {
    refreshSessionMock
      .mockResolvedValueOnce({ data: { session: { access_token: "renewed" } }, error: null })
      .mockResolvedValueOnce({ data: { session: null }, error: new Error("refresh failed") });

    const { refreshAccessToken } = await import("./api");

    expect(await refreshAccessToken()).toBe("renewed");
    expect(await refreshAccessToken()).toBeNull();
    expect(assignMock).not.toHaveBeenCalled();
  });

  it("does not redirect on 401 auth.token_expired inside withSuppressAuthRedirect", async () => {
    const now = Math.floor(Date.now() / 1000);
    getSessionMock.mockResolvedValue({
      data: { session: { access_token: "expired-on-server", expires_at: now + 300 } },
    });
    globalThis.fetch = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            error: {
              code: "auth.token_expired",
              message: "Your session has expired. Sign in again.",
              details: {},
              request_id: "6f1c1a8e-3f0e-4c38-9a0e-2a8f4b1d9c11",
            },
          }),
          { status: 401, headers: { "Content-Type": "application/json" } },
        ),
    ) as typeof fetch;

    const { api, withSuppressAuthRedirect } = await import("./api");
    await withSuppressAuthRedirect(() => api.GET("/api/v1/me"));

    expect(assignMock).not.toHaveBeenCalled();
  });

  it("rejects a network failure with the reference that was sent", async () => {
    const now = Math.floor(Date.now() / 1000);
    getSessionMock.mockResolvedValue({
      data: { session: { access_token: "token", expires_at: now + 300 } },
    });
    let sentId: string | null = null;
    globalThis.fetch = vi.fn(async (request: Request) => {
      sentId = request.headers.get("X-Request-ID");
      throw new TypeError("Failed to fetch");
    }) as unknown as typeof fetch;

    const { api } = await import("./api");
    const error = await api.GET("/api/v1/me").catch((reason: unknown) => reason);

    expect(sentId).toBeTruthy();
    expect(error).toMatchObject({ code: "network.unreachable", requestId: sentId });
  });
});
