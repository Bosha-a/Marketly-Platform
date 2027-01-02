// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
}));

import { LibraryGrid } from "./LibraryGrid";
import { useLibrary, type LibraryApiClient } from "./useLibrary";
import { useContentItem, type ContentItemApiClient } from "./useContentItem";

type ContentListItem = components["schemas"]["ContentListItem"];

function makeItem(overrides: Partial<ContentListItem> = {}): ContentListItem {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    platform: "instagram",
    caption_preview: "عرض القهوة الجديدة اليوم",
    thumbnail_url: "https://example.test/thumb.png",
    brand_kit_name: "Roastery",
    text_model: "fake-text-gemini",
    image_model: "fake-image-gemini",
    is_favorite: false,
    created_at: "2026-12-15T10:00:00Z",
    ...overrides,
  };
}

describe("LibraryGrid", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders loading, empty with Generate link, error with retry, and success states", () => {
    const onRetry = vi.fn();

    const { rerender } = render(
      <LibraryGrid
        items={[]}
        isLoading
        isError={false}
        hasNextPage={false}
        isFetchingNextPage={false}
        onLoadMore={vi.fn()}
        onRetry={onRetry}
      />,
    );
    expect(screen.getByRole("status")).toBeInTheDocument();

    rerender(
      <LibraryGrid
        items={[]}
        isLoading={false}
        isError={false}
        hasNextPage={false}
        isFetchingNextPage={false}
        onLoadMore={vi.fn()}
        onRetry={onRetry}
      />,
    );
    const generateLink = screen.getByRole("link", { name: /generate your first post/i });
    expect(generateLink).toHaveAttribute("href", "/generate");

    rerender(
      <LibraryGrid
        items={[]}
        isLoading={false}
        isError
        errorMessage="Network error"
        hasNextPage={false}
        isFetchingNextPage={false}
        onLoadMore={vi.fn()}
        onRetry={onRetry}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Network error");
    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    const imageItem = makeItem();
    const captionOnly = makeItem({
      id: "22222222-2222-2222-2222-222222222222",
      platform: "linkedin",
      caption_preview: "Text only post",
      thumbnail_url: null,
      image_model: null,
    });
    rerender(
      <LibraryGrid
        items={[imageItem, captionOnly]}
        isLoading={false}
        isError={false}
        hasNextPage={false}
        isFetchingNextPage={false}
        onLoadMore={vi.fn()}
        onRetry={onRetry}
      />,
    );

    const arabicPreview = screen.getByText(imageItem.caption_preview);
    expect(arabicPreview).toHaveAttribute("dir", "auto");
    expect(screen.getAllByText("Roastery")).toHaveLength(2);
    expect(screen.getAllByText(/fake-text-gemini/)).toHaveLength(2);
    expect(screen.getByText(/fake-image-gemini/)).toBeInTheDocument();
    expect(screen.getByText(/caption only/i)).toBeInTheDocument();
  });

  it("toggles favorite optimistically without refetch and rolls back on failure, and removes item on confirmed delete", async () => {
    const item = makeItem({ is_favorite: false, caption_preview: "Spring promo" });
    const listGet = vi.fn().mockResolvedValueOnce({
      data: { items: [item], next_cursor: null },
    });
    const patchMock = vi
      .fn()
      .mockResolvedValueOnce({
        error: {
          error: {
            code: "internal.error",
            message: "Favorite update failed.",
            details: {},
            request_id: "33333333-3333-3333-3333-333333333333",
          },
        },
      });
    const deleteMock = vi.fn().mockResolvedValueOnce({});

    const listClient: LibraryApiClient = {
      GET: listGet as unknown as LibraryApiClient["GET"],
    };
    const itemClient: ContentItemApiClient = {
      GET: vi.fn() as unknown as ContentItemApiClient["GET"],
      PATCH: patchMock as unknown as ContentItemApiClient["PATCH"],
      DELETE: deleteMock as unknown as ContentItemApiClient["DELETE"],
    };

    function Harness() {
      const lib = useLibrary({ client: listClient });
      const { toggleFavorite, deleteItem, favoriteErrors } = useContentItem(item.id, {
        client: itemClient,
      });
      const [pendingDelete, setPendingDelete] = React.useState<ContentListItem | null>(null);

      return (
        <div>
          <LibraryGrid
            items={lib.items}
            isLoading={lib.isLoading}
            isError={lib.isError}
            hasNextPage={lib.hasNextPage}
            isFetchingNextPage={lib.isFetchingNextPage}
            onLoadMore={() => void lib.fetchNextPage()}
            onRetry={() => void lib.refetch()}
            onToggleFavorite={(target) => {
              void toggleFavorite(target.id, !target.is_favorite).catch(() => undefined);
            }}
            onRequestDelete={(target) => setPendingDelete(target)}
            favoriteErrors={favoriteErrors}
          />
          {pendingDelete && (
            <div role="dialog">
              <button
                type="button"
                onClick={() => {
                  void deleteItem(pendingDelete.id).then(() => setPendingDelete(null));
                }}
              >
                Confirm delete
              </button>
            </div>
          )}
        </div>
      );
    }

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
    render(<Harness />, { wrapper });

    const favBtn = await screen.findByRole("button", { name: /^favorite$/i });
    fireEvent.click(favBtn);

    // Rolled back after failure and shows error, without refetching GET /content.
    expect(await screen.findByRole("alert")).toHaveTextContent(/Something went wrong\. Try again\. Reference: \S+/);
    expect(screen.getByRole("button", { name: /^favorite$/i })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(listGet).toHaveBeenCalledTimes(1);

    // Confirm delete removes item from the grid.
    fireEvent.click(screen.getByRole("button", { name: /^delete instagram post from /i }));
    fireEvent.click(screen.getByRole("button", { name: /confirm delete/i }));

    await waitFor(() => {
      expect(screen.queryByText("Spring promo")).not.toBeInTheDocument();
    });
    expect(deleteMock).toHaveBeenCalledTimes(1);
  });

  it("says no posts match when filters are active, instead of the first-post invitation", () => {
    const onClearFilters = vi.fn();
    render(
      <LibraryGrid
        items={[]}
        isLoading={false}
        isError={false}
        hasNextPage={false}
        isFetchingNextPage={false}
        hasActiveFilters
        onClearFilters={onClearFilters}
        onLoadMore={vi.fn()}
        onRetry={vi.fn()}
      />,
    );

    expect(screen.getByText(/no posts match these filters/i)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /generate your first post/i })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /clear filters/i }));
    expect(onClearFilters).toHaveBeenCalledTimes(1);
  });

  it("keeps loaded posts when a later page fails and offers to try again", () => {
    const onLoadMore = vi.fn();
    render(
      <LibraryGrid
        items={[makeItem({ caption_preview: "Already loaded" })]}
        isLoading={false}
        isError={false}
        hasNextPage
        isFetchingNextPage={false}
        loadMoreErrorMessage="Could not load more posts."
        onLoadMore={onLoadMore}
        onRetry={vi.fn()}
      />,
    );

    expect(screen.getByText("Already loaded")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not load more posts.");
    fireEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(onLoadMore).toHaveBeenCalledTimes(1);
  });

  it("shows a successful favorite immediately, before the server answers", async () => {
    const item = makeItem({ is_favorite: false, caption_preview: "Optimistic" });
    let resolvePatch: (value: unknown) => void = () => undefined;
    const patchMock = vi.fn().mockImplementation(
      () =>
        new Promise((resolve) => {
          resolvePatch = resolve;
        }),
    );
    const listClient: LibraryApiClient = {
      GET: vi.fn().mockResolvedValue({
        data: { items: [item], next_cursor: null },
      }) as unknown as LibraryApiClient["GET"],
    };
    const itemClient: ContentItemApiClient = {
      GET: vi.fn() as unknown as ContentItemApiClient["GET"],
      PATCH: patchMock as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };

    function Harness() {
      const lib = useLibrary({ client: listClient });
      const { toggleFavorite } = useContentItem(item.id, { client: itemClient });
      return (
        <LibraryGrid
          items={lib.items}
          isLoading={lib.isLoading}
          isError={lib.isError}
          hasNextPage={lib.hasNextPage}
          isFetchingNextPage={lib.isFetchingNextPage}
          onLoadMore={() => void lib.fetchNextPage()}
          onRetry={() => void lib.refetch()}
          onToggleFavorite={(target) => {
            void toggleFavorite(target.id, !target.is_favorite).catch(() => undefined);
          }}
        />
      );
    }

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <Harness />
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: /^favorite$/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /^favorite$/i })).toHaveAttribute(
        "aria-pressed",
        "true",
      );
    });
    expect(patchMock).toHaveBeenCalledTimes(1);

    resolvePatch({ data: { ...item, caption: "Optimistic", is_favorite: true } });
  });

  it.each([false, true])(
    "keeps Load more when every loaded post is gone but more pages exist (filters: %s)",
    (hasActiveFilters) => {
      const onLoadMore = vi.fn();
      render(
        <LibraryGrid
          items={[]}
          isLoading={false}
          isError={false}
          hasNextPage
          isFetchingNextPage={false}
          hasActiveFilters={hasActiveFilters}
          onLoadMore={onLoadMore}
          onRetry={vi.fn()}
        />,
      );
      expect(screen.queryByText(/any saved posts yet|no posts match/i)).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: /load more/i }));
      expect(onLoadMore).toHaveBeenCalledTimes(1);
    },
  );
});
