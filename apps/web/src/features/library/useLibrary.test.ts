// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
}));

import { useLibrary, type LibraryApiClient } from "./useLibrary";

type ContentListItem = components["schemas"]["ContentListItem"];

function makeItem(id: string): ContentListItem {
  return {
    id,
    platform: "instagram",
    caption_preview: `Post ${id}`,
    thumbnail_url: "https://example.test/thumb.png",
    brand_kit_name: "Roastery",
    text_model: "fake-text-gemini",
    image_model: "fake-image-gemini",
    is_favorite: false,
    created_at: "2026-12-15T10:00:00Z",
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

describe("useLibrary", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", "/library");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("fetches pages using next_cursor, stops when null, and resets when filters change", async () => {
    const getMock = vi
      .fn()
      .mockResolvedValueOnce({
        data: { items: [makeItem("1")], next_cursor: "cursor-1" },
      })
      .mockResolvedValueOnce({
        data: { items: [makeItem("2")], next_cursor: null },
      })
      .mockResolvedValueOnce({
        data: { items: [makeItem("3")], next_cursor: null },
      });

    const client: LibraryApiClient = {
      GET: getMock as unknown as LibraryApiClient["GET"],
    };

    const { result } = renderHook(() => useLibrary({ client }), {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(result.current.items.map((i) => i.id)).toEqual(["1"]);
    });
    expect(result.current.hasNextPage).toBe(true);

    await act(async () => {
      await result.current.fetchNextPage();
    });

    await waitFor(() => {
      expect(result.current.items.map((i) => i.id)).toEqual(["1", "2"]);
    });
    expect(result.current.hasNextPage).toBe(false);
    expect(getMock.mock.calls[1]?.[1]?.params.query?.cursor).toBe("cursor-1");

    act(() => {
      result.current.setFilters({ platform: "linkedin" });
    });

    await waitFor(() => {
      expect(result.current.items.map((i) => i.id)).toEqual(["3"]);
    });
    expect(window.location.search).toContain("platform=linkedin");
    expect(getMock.mock.calls[2]?.[1]?.params.query?.cursor).toBeUndefined();
    expect(getMock.mock.calls[2]?.[1]?.params.query?.platform).toBe("linkedin");
  });
});
