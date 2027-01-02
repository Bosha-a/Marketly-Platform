// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const GET = vi.fn();
vi.mock("@/lib/api", () => ({ api: { GET } }));
const { refreshModelsAfter, useModels } = await import("./useModels");

describe("useModels", () => {
  afterEach(() => {
    cleanup();
    vi.resetAllMocks();
  });
  function setup() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    return { client, ...renderHook(() => useModels(), { wrapper }) };
  }

  it("loads the catalog, and again only after a model was withdrawn", async () => {
    GET.mockResolvedValue({ data: { providers: {} } });
    const { client, result } = setup();
    expect(result.current.isLoading).toBe(true);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    act(() => refreshModelsAfter(client, "rate_limited.per_minute"));
    expect(GET).toHaveBeenCalledTimes(1);
    act(() => refreshModelsAfter(client, "model.disabled"));
    await waitFor(() => expect(GET).toHaveBeenCalledTimes(2));
  });

  it("keeps the code and reference of a failure", async () => {
    GET.mockResolvedValue({ error: { error: { code: "internal.error", request_id: "r1" } } });
    const { result } = setup();
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error).toMatchObject({ code: "internal.error", requestId: "r1" });
  });
});
