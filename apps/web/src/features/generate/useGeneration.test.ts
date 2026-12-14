// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
}));

import { useGeneration, type GenerationApiClient } from "./useGeneration";

type GenerationOut = components["schemas"]["GenerationOut"];

function makeGeneration(overrides: Partial<GenerationOut> = {}): GenerationOut {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    status: "queued",
    stage: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "fake-text-gemini",
    image_model: "fake-image-gemini",
    error: null,
    content_id: null,
    created_at: "2026-12-14T10:00:00Z",
    started_at: null,
    finished_at: null,
    ...overrides,
  };
}

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return React.createElement(QueryClientProvider, { client: queryClient }, children);
  };
}

describe("useGeneration", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("polls every 2,000 ms while queued or running and stops on succeeded", async () => {
    const getMock = vi
      .fn()
      .mockResolvedValueOnce({ data: makeGeneration({ status: "queued", stage: null }) })
      .mockResolvedValueOnce({ data: makeGeneration({ status: "running", stage: "caption" }) })
      .mockResolvedValueOnce({ data: makeGeneration({ status: "running", stage: "image" }) })
      .mockResolvedValueOnce({
        data: makeGeneration({
          status: "succeeded",
          stage: null,
          content_id: "22222222-2222-2222-2222-222222222222",
        }),
      });

    const client: GenerationApiClient = {
      GET: getMock as unknown as GenerationApiClient["GET"],
      POST: vi.fn() as unknown as GenerationApiClient["POST"],
    };

    const { result } = renderHook(
      () => useGeneration("11111111-1111-1111-1111-111111111111", { client }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(getMock).toHaveBeenCalledTimes(1);
    expect(result.current.generation?.status).toBe("queued");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(getMock).toHaveBeenCalledTimes(2);
    expect(result.current.generation?.stage).toBe("caption");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(getMock).toHaveBeenCalledTimes(3);
    expect(result.current.generation?.stage).toBe("image");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(getMock).toHaveBeenCalledTimes(4);
    expect(result.current.generation?.status).toBe("succeeded");

    // No more polls once terminal.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(getMock).toHaveBeenCalledTimes(4);
    expect(result.current.timedOut).toBe(false);
  });

  it.each(["succeeded", "partially_succeeded", "failed", "canceled"] as const)(
    "stops polling on terminal status %s",
    async (terminalStatus) => {
      const getMock = vi.fn().mockResolvedValue({
        data: makeGeneration({ status: terminalStatus, stage: null }),
      });
      const client: GenerationApiClient = {
        GET: getMock as unknown as GenerationApiClient["GET"],
        POST: vi.fn() as unknown as GenerationApiClient["POST"],
      };

      const { result } = renderHook(
        () => useGeneration("11111111-1111-1111-1111-111111111111", { client }),
        { wrapper: createWrapper() },
      );

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(result.current.generation?.status).toBe(terminalStatus);
      const callsAtStop = getMock.mock.calls.length;

      await act(async () => {
        await vi.advanceTimersByTimeAsync(10_000);
      });
      expect(getMock).toHaveBeenCalledTimes(callsAtStop);
      expect(result.current.timedOut).toBe(false);
    },
  );

  it("stops polling at 300,000 ms and reports timedOut", async () => {
    const getMock = vi.fn().mockResolvedValue({
      data: makeGeneration({ status: "running", stage: "image" }),
    });
    const client: GenerationApiClient = {
      GET: getMock as unknown as GenerationApiClient["GET"],
      POST: vi.fn() as unknown as GenerationApiClient["POST"],
    };

    const { result } = renderHook(
      () => useGeneration("11111111-1111-1111-1111-111111111111", { client }),
      { wrapper: createWrapper() },
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(result.current.timedOut).toBe(false);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(300_000);
    });
    expect(result.current.timedOut).toBe(true);
    const countAtTimeout = getMock.mock.calls.length;

    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000);
    });
    expect(getMock).toHaveBeenCalledTimes(countAtTimeout);
  });

  it("resets timedOut and polls again when a new generationId follows a timed-out one", async () => {
    const getMock = vi.fn().mockResolvedValue({
      data: makeGeneration({ status: "running", stage: "image" }),
    });
    const client: GenerationApiClient = {
      GET: getMock as unknown as GenerationApiClient["GET"],
      POST: vi.fn() as unknown as GenerationApiClient["POST"],
    };

    const { result, rerender } = renderHook(
      ({ id }: { id: string }) => useGeneration(id, { client }),
      {
        wrapper: createWrapper(),
        initialProps: { id: "11111111-1111-1111-1111-111111111111" },
      },
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(300_000);
    });
    expect(result.current.timedOut).toBe(true);

    getMock.mockClear();
    rerender({ id: "33333333-3333-3333-3333-333333333333" });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });

    expect(result.current.timedOut).toBe(false);
    expect(getMock).toHaveBeenCalledWith("/api/v1/generations/{generation_id}", {
      params: { path: { generation_id: "33333333-3333-3333-3333-333333333333" } },
    });
  });
});
