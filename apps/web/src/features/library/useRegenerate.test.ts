// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
  redirectToSignIn: vi.fn(),
  refreshAccessToken: vi.fn().mockResolvedValue(null),
  withSuppressAuthRedirect: <T,>(fn: () => Promise<T>) => fn(),
}));

import { type RegenerateApiClient, useRegenerate } from "./useRegenerate";

type GenerationOut = components["schemas"]["GenerationOut"];
type RegenerateRequest = components["schemas"]["RegenerateRequest"];

function makeGeneration(overrides: Partial<GenerationOut> = {}): GenerationOut {
  return {
    id: "gen-1",
    status: "queued",
    stage: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "fake-text-gemini",
    image_model: null,
    error: null,
    content_id: null,
    created_at: "2026-12-20T10:00:00Z",
    started_at: null,
    finished_at: null,
    ...overrides,
  };
}

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return React.createElement(QueryClientProvider, { client: queryClient }, children);
  };
}

const REQ_BODY: RegenerateRequest = {
  scope: "caption",
  brand_kit_id: "kit-1",
  provider: "gemini",
  text_model: "fake-text-gemini",
  image_model: null,
  logo_overlay: null,
};

describe("useRegenerate", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("posts with one Idempotency-Key per open, polls through useGeneration, and returns new content_id", async () => {
    const postMock = vi.fn().mockResolvedValue({ data: makeGeneration({ id: "gen-regen-1" }) });
    const getMock = vi
      .fn()
      .mockResolvedValueOnce({ data: makeGeneration({ id: "gen-regen-1", status: "running", stage: "caption" }) })
      .mockResolvedValueOnce({
        data: makeGeneration({
          id: "gen-regen-1",
          status: "succeeded",
          stage: null,
          content_id: "item-new-1",
        }),
      });
    const onSucceeded = vi.fn();

    const client: RegenerateApiClient = {
      POST: postMock as unknown as RegenerateApiClient["POST"],
      GET: getMock as unknown as RegenerateApiClient["GET"],
    };

    const { result } = renderHook(
      () => useRegenerate("item-src-1", { client, onSucceeded }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await result.current.submit(REQ_BODY);
    });
    const firstKey = postMock.mock.calls[0]?.[1]?.headers?.["Idempotency-Key"];
    expect(typeof firstKey).toBe("string");
    expect(firstKey.length).toBeGreaterThanOrEqual(8);

    // Submitting again without reset reuses the exact same key (double-submit replay).
    await act(async () => {
      await result.current.submit(REQ_BODY);
    });
    expect(postMock.mock.calls[1]?.[1]?.headers?.["Idempotency-Key"]).toBe(firstKey);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(result.current.generation?.status).toBe("running");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(result.current.newContentId).toBe("item-new-1");
    expect(onSucceeded).toHaveBeenCalledTimes(1);
    expect(onSucceeded).toHaveBeenCalledWith("item-new-1", "succeeded");

    // Reset (next dialog open) generates a fresh key.
    act(() => {
      result.current.reset();
    });
    await act(async () => {
      await result.current.submit(REQ_BODY);
    });
    const secondKey = postMock.mock.calls[2]?.[1]?.headers?.["Idempotency-Key"];
    expect(secondKey).not.toBe(firstKey);
  });

  it("surfaces the API error envelope on failed POST", async () => {
    const postMock = vi.fn().mockResolvedValue({
      error: {
        error: {
          code: "rate_limited.per_minute",
          message: "You've started 10 generations in the last minute. Try again in 12 seconds.",
          details: { retry_after_s: 12 },
          request_id: "99999999-9999-9999-9999-999999999999",
        },
      },
    });

    const client: RegenerateApiClient = {
      POST: postMock as unknown as RegenerateApiClient["POST"],
      GET: vi.fn() as unknown as RegenerateApiClient["GET"],
    };

    const { result } = renderHook(
      () => useRegenerate("item-src-1", { client }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await result.current.submit(REQ_BODY);
    });

    expect(result.current.submitError?.code).toBe("rate_limited.per_minute");
    expect(result.current.submitError?.message).toContain("12 seconds");
    expect(result.current.generationId).toBeNull();
  });

  it("refreshes the session and retries once with the same key on auth.token_expired", async () => {
    const postMock = vi
      .fn()
      .mockResolvedValueOnce({
        error: {
          error: {
            code: "auth.token_expired",
            message: "Your session has expired.",
            details: {},
            request_id: "99999999-9999-9999-9999-999999999999",
          },
        },
      })
      .mockResolvedValueOnce({ data: makeGeneration({ id: "gen-after-refresh" }) });
    const refreshToken = vi.fn().mockResolvedValue("fresh-token");
    const client: RegenerateApiClient = {
      POST: postMock as unknown as RegenerateApiClient["POST"],
      GET: vi.fn().mockResolvedValue({
        data: makeGeneration({ id: "gen-after-refresh" }),
      }) as unknown as RegenerateApiClient["GET"],
    };

    const { result } = renderHook(
      () => useRegenerate("item-src-1", { client, refreshToken }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await result.current.submit(REQ_BODY);
    });

    expect(refreshToken).toHaveBeenCalledTimes(1);
    expect(postMock).toHaveBeenCalledTimes(2);
    const firstKey = postMock.mock.calls[0]?.[1]?.headers?.["Idempotency-Key"];
    const retryKey = postMock.mock.calls[1]?.[1]?.headers?.["Idempotency-Key"];
    expect(retryKey).toBe(firstKey);
    expect(result.current.submitError).toBeNull();
    expect(result.current.generationId).toBe("gen-after-refresh");
  });

  it("shows a network error instead of rejecting when the request cannot be sent", async () => {
    const postMock = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    const client: RegenerateApiClient = {
      POST: postMock as unknown as RegenerateApiClient["POST"],
      GET: vi.fn() as unknown as RegenerateApiClient["GET"],
    };

    const { result } = renderHook(
      () => useRegenerate("item-src-1", { client }),
      { wrapper: createWrapper() },
    );

    let returned: unknown = "unset";
    await act(async () => {
      returned = await result.current.submit(REQ_BODY);
    });

    expect(returned).toBeNull();
    expect(result.current.submitError?.code).toBe("network.unreachable");
    expect(result.current.isSubmitting).toBe(false);
  });

  it("keeps the key for an identical retry and makes a new one when the request changes", async () => {
    const postMock = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    const client: RegenerateApiClient = {
      POST: postMock as unknown as RegenerateApiClient["POST"],
      GET: vi.fn() as unknown as RegenerateApiClient["GET"],
    };
    const { result } = renderHook(() => useRegenerate("item-src-1", { client }), {
      wrapper: createWrapper(),
    });

    for (const body of [REQ_BODY, { ...REQ_BODY }, { ...REQ_BODY, text_model: "other-model" }]) {
      await act(async () => {
        await result.current.submit(body);
      });
    }

    const keys = postMock.mock.calls.map((call) => call[1].headers["Idempotency-Key"]);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });
});
