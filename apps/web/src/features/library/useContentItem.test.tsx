// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { type InfiniteData, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  api: {},
  redirectToSignIn: vi.fn(),
  refreshAccessToken: vi.fn().mockResolvedValue(null),
  withSuppressAuthRedirect: <T,>(fn: () => Promise<T>) => fn(),
}));

import { ItemView } from "./ItemView";
import type { ContentItemApiClient, ContentItemOut } from "./useContentItem";
import { type ContentPage, contentKeys, useLibrary, type LibraryApiClient } from "./useLibrary";

const ID = "22222222-2222-2222-2222-222222222222";

function makeDetail(overrides: Partial<ContentItemOut> = {}): ContentItemOut {
  return {
    id: ID,
    generation_id: "11111111-1111-1111-1111-111111111111",
    source_content_id: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "fake-text-gemini",
    image_model: "fake-image-gemini",
    caption: "Old caption",
    original_caption: "Old caption",
    hashtags: [],
    image_url: "https://example.test/image-1.png",
    download_url: "https://example.test/download-1.png",
    image_width: 1080,
    image_height: 1350,
    brand_kit_snapshot: {
      id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
      name: "Roastery",
      colors: [{ hex: "#112233", role: "primary", label: null }],
      fonts: {
        heading: { family: "Inter", fallback: "sans-serif" },
        body: { family: "Inter", fallback: "sans-serif" },
      },
      logo_kinds: [],
    },
    is_favorite: false,
    versions: [],
    created_at: "2026-12-15T10:00:00Z",
    updated_at: "2026-12-15T10:00:00Z",
    regeneration: {
      brand_kit_id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
      brand_kit_name: "Roastery",
      provider: "gemini",
      text_model: "fake-text-gemini",
      image_model: "fake-image-gemini",
      logo_overlay: null,
      image_retry_available: false,
    },
    ...overrides,
  };
}

function apiError(message: string) {
  return { error: { error: { code: "internal.error", message, details: {}, request_id: "r" } } };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

function setup(mocks: { GET?: unknown; PATCH?: unknown; DELETE?: unknown }, onDeleted?: () => void) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const client = {
    GET: mocks.GET ?? vi.fn(),
    PATCH: mocks.PATCH ?? vi.fn(),
    DELETE: mocks.DELETE ?? vi.fn(),
  } as unknown as ContentItemApiClient;
  render(
    <QueryClientProvider client={queryClient}>
      <ItemView contentId={ID} client={client} onDeleted={onDeleted} />
    </QueryClientProvider>,
  );
  return queryClient;
}

describe("useContentItem", () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("keeps the post and an unsaved caption when a background refresh fails", async () => {
    const GET = vi
      .fn()
      .mockResolvedValueOnce({ data: makeDetail() })
      .mockResolvedValue(apiError("Temporary failure"));
    const queryClient = setup({ GET });

    fireEvent.change(await screen.findByLabelText("Caption"), { target: { value: "My draft" } });
    await act(async () => {
      await queryClient.refetchQueries({ queryKey: contentKeys.detail(ID) });
      // React Query notifies components on a timer, so let the failure reach the screen.
      await new Promise((resolve) => setTimeout(resolve, 20));
    });

    expect(GET).toHaveBeenCalledTimes(2);
    expect(queryClient.getQueryState(contentKeys.detail(ID))?.status).toBe("error");
    expect(screen.getByLabelText("Caption")).toHaveValue("My draft");
  });

  it("sends changes to one post in order, and a favorite response never restores an old caption", async () => {
    const favorite = deferred<unknown>();
    const PATCH = vi
      .fn()
      .mockReturnValueOnce(favorite.promise)
      .mockResolvedValueOnce({ data: makeDetail({ caption: "New caption", is_favorite: true }) });
    setup({ GET: vi.fn().mockResolvedValue({ data: makeDetail() }), PATCH });

    const caption = await screen.findByLabelText("Caption");
    fireEvent.click(screen.getByRole("button", { name: "Favorite" }));
    await waitFor(() => expect(PATCH).toHaveBeenCalledTimes(1));
    fireEvent.change(caption, { target: { value: "New caption" } });
    fireEvent.click(screen.getByRole("button", { name: /save caption/i }));
    await screen.findByRole("button", { name: /saving/i });

    // The caption waits for the favorite, so the server can't apply them out of order.
    expect(PATCH).toHaveBeenCalledTimes(1);
    await act(async () => {
      favorite.resolve({ data: makeDetail({ is_favorite: true }) });
    });

    await screen.findByRole("button", { name: /save caption/i });
    expect(PATCH).toHaveBeenCalledTimes(2);
    expect(screen.getByLabelText("Caption")).toHaveValue("New caption");
    expect(screen.getByRole("button", { name: "Favorite" })).toHaveAttribute("aria-pressed", "true");
  });

  it("ends on the last of two quick favorite clicks", async () => {
    const first = deferred<unknown>();
    const PATCH = vi
      .fn()
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce({ data: makeDetail({ is_favorite: false }) });
    setup({ GET: vi.fn().mockResolvedValue({ data: makeDetail() }), PATCH });

    const button = await screen.findByRole("button", { name: "Favorite" });
    fireEvent.click(button);
    await waitFor(() => expect(button).toHaveAttribute("aria-pressed", "true"));
    fireEvent.click(button);
    await waitFor(() => expect(button).toHaveAttribute("aria-pressed", "false"));
    expect(PATCH).toHaveBeenCalledTimes(1);

    await act(async () => {
      first.resolve({ data: makeDetail({ is_favorite: true }) });
    });
    await waitFor(() => expect(PATCH).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(button).toHaveAttribute("aria-pressed", "false"));
  });

  it("keeps the image on screen when a save response has no image links", async () => {
    const PATCH = vi.fn().mockResolvedValue({
      data: makeDetail({ caption: "Saved", image_url: null, download_url: null }),
    });
    setup({ GET: vi.fn().mockResolvedValue({ data: makeDetail() }), PATCH });

    fireEvent.change(await screen.findByLabelText("Caption"), { target: { value: "Saved" } });
    fireEvent.click(screen.getByRole("button", { name: /save caption/i }));

    await screen.findByRole("button", { name: /revert/i });
    expect(screen.getByRole("link", { name: /download/i })).toHaveAttribute(
      "href",
      "https://example.test/download-1.png",
    );
  });

  it("renews the image links before they expire, without touching an unsaved caption", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const GET = vi
      .fn()
      .mockResolvedValueOnce({ data: makeDetail() })
      .mockResolvedValue({
        data: makeDetail({ download_url: "https://example.test/download-2.png" }),
      });
    setup({ GET });
    fireEvent.change(await screen.findByLabelText("Caption"), { target: { value: "My draft" } });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(599_000);
    });

    expect(screen.getByRole("link", { name: /download/i })).toHaveAttribute(
      "href",
      "https://example.test/download-2.png",
    );
    expect(screen.getByLabelText("Caption")).toHaveValue("My draft");
  });

  it("confirms a delete without requesting the deleted post again", async () => {
    const GET = vi.fn().mockResolvedValue({ data: makeDetail() });
    const onDeleted = vi.fn();
    setup({ GET, DELETE: vi.fn().mockResolvedValue({}) }, onDeleted);

    fireEvent.click(await screen.findByRole("button", { name: /^delete$/i }));
    fireEvent.click(screen.getByRole("button", { name: /confirm delete/i }));

    expect(await screen.findByText(/post deleted/i)).toBeInTheDocument();
    expect(screen.queryByText(/could not be found/i)).toBeNull();
    expect(onDeleted).toHaveBeenCalledTimes(1);
    expect(GET).toHaveBeenCalledTimes(1);
  });

  it("does not bring a deleted post back from a list request that was already running", async () => {
    const card = {
      id: ID,
      platform: "instagram" as const,
      caption_preview: "Old caption",
      thumbnail_url: null,
      brand_kit_name: "Roastery",
      text_model: "t",
      image_model: null,
      is_favorite: false,
      created_at: "2026-12-15T10:00:00Z",
    };
    const stale = deferred<unknown>();
    const listGet = vi
      .fn()
      .mockResolvedValueOnce({ data: { items: [card], next_cursor: null } })
      .mockReturnValueOnce(stale.promise)
      .mockResolvedValue({ data: { items: [], next_cursor: null } });
    function List() {
      const lib = useLibrary({ client: { GET: listGet } as unknown as LibraryApiClient });
      return <p>cards: {lib.items.length}</p>;
    }
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const client = {
      GET: vi.fn().mockResolvedValue({ data: makeDetail() }),
      PATCH: vi.fn(),
      DELETE: vi.fn().mockResolvedValue({}),
    } as unknown as ContentItemApiClient;
    render(
      <QueryClientProvider client={queryClient}>
        <List />
        <ItemView contentId={ID} client={client} />
      </QueryClientProvider>,
    );
    await screen.findByText("cards: 1");
    fireEvent.click(await screen.findByRole("button", { name: /^delete$/i }));
    void queryClient.refetchQueries({ queryKey: contentKeys.lists() });
    await waitFor(() => expect(listGet).toHaveBeenCalledTimes(2));

    fireEvent.click(screen.getByRole("button", { name: /confirm delete/i }));
    await screen.findByText("cards: 0");
    await act(async () => {
      stale.resolve({ data: { items: [card], next_cursor: null } });
    });

    expect(screen.getByText("cards: 0")).toBeInTheDocument();
    const cached = queryClient.getQueryData<InfiniteData<ContentPage>>(contentKeys.list({}));
    expect(cached?.pages.flatMap((page) => page.items)).toEqual([]);
  });
});
