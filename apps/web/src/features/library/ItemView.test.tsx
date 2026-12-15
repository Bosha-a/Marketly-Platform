// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
}));

import { ItemView } from "./ItemView";
import type { ContentItemApiClient } from "./useContentItem";

type ContentItemOut = components["schemas"]["ContentItemOut"];

function makeDetail(overrides: Partial<ContentItemOut> = {}): ContentItemOut {
  return {
    id: "22222222-2222-2222-2222-222222222222",
    generation_id: "11111111-1111-1111-1111-111111111111",
    source_content_id: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "fake-text-gemini",
    image_model: "fake-image-gemini",
    caption: "إطلاق قهوة الصباح الجديدة",
    original_caption: "إطلاق قهوة الصباح الأصلية",
    hashtags: ["قهوة", "#صباح"],
    image_url: "https://example.test/image.png",
    download_url: "https://example.test/download.png?download=marketly-instagram-2026-12-15.png",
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
    ...overrides,
  };
}

function renderWithQuery(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  );
}

describe("ItemView", () => {
  const writeTextMock = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextMock.mockResolvedValue(undefined) },
      configurable: true,
    });
  });

  afterEach(() => {
    cleanup();
  });

  it("renders loading, error with retry, and success with copy, download, edit, and revert", async () => {
    const detail = makeDetail();
    const getMock = vi
      .fn()
      .mockResolvedValueOnce({
        error: {
          error: {
            code: "internal.error",
            message: "Temporary failure",
            details: {},
            request_id: "99999999-9999-9999-9999-999999999999",
          },
        },
      })
      .mockResolvedValueOnce({ data: detail });
    const patchMock = vi.fn().mockResolvedValue({
      data: makeDetail({ caption: "إطلاق قهوة الصباح الأصلية" }),
    });

    const client: ContentItemApiClient = {
      GET: getMock as unknown as ContentItemApiClient["GET"],
      PATCH: patchMock as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };

    renderWithQuery(<ItemView contentId={detail.id} client={client} />);

    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent("Temporary failure");

    fireEvent.click(screen.getByRole("button", { name: /retry/i }));

    const captionInput = await screen.findByLabelText(/caption/i);
    expect(captionInput).toHaveAttribute("dir", "auto");

    const dlLink = screen.getByRole("link", { name: /download/i });
    expect(dlLink).toHaveAttribute("href", detail.download_url);

    fireEvent.click(screen.getByRole("button", { name: /copy/i }));
    await waitFor(() => {
      expect(writeTextMock).toHaveBeenCalledWith(
        "إطلاق قهوة الصباح الجديدة\n\n#قهوة #صباح",
      );
    });

    writeTextMock.mockRejectedValueOnce(new Error("Denied"));
    fireEvent.click(screen.getByRole("button", { name: /copy|copied/i }));
    expect(await screen.findByText(/copy failed/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /revert/i }));
    await waitFor(() => {
      expect(patchMock).toHaveBeenCalledWith("/api/v1/content/{content_id}", {
        params: { path: { content_id: detail.id } },
        body: { revert_caption: true },
      });
    });
  });

  it("renders caption-only placeholder and hides Download when image_url is null", async () => {
    const detail = makeDetail({
      image_url: null,
      download_url: null,
      image_width: null,
      image_height: null,
      image_model: null,
    });
    const client: ContentItemApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: detail }) as unknown as ContentItemApiClient["GET"],
      PATCH: vi.fn() as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };

    renderWithQuery(<ItemView contentId={detail.id} client={client} />);

    expect(await screen.findByText(/caption only/i)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /download/i })).not.toBeInTheDocument();
  });

  it("opens delete confirmation dialog, navigates back on confirm, and preserves item on delete failure", async () => {
    const detail = makeDetail();
    const deleteMock = vi
      .fn()
      .mockResolvedValueOnce({
        error: {
          error: {
            code: "internal.error",
            message: "Could not delete post.",
            details: {},
            request_id: "88888888-8888-8888-8888-888888888888",
          },
        },
      })
      .mockResolvedValueOnce({});
    const onDeleted = vi.fn();

    const client: ContentItemApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: detail }) as unknown as ContentItemApiClient["GET"],
      PATCH: vi.fn() as unknown as ContentItemApiClient["PATCH"],
      DELETE: deleteMock as unknown as ContentItemApiClient["DELETE"],
    };

    renderWithQuery(<ItemView contentId={detail.id} client={client} onDeleted={onDeleted} />);

    fireEvent.click(await screen.findByRole("button", { name: /^delete$/i }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(/instagram/i);

    fireEvent.click(screen.getByRole("button", { name: /confirm delete/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not delete post.");
    expect(onDeleted).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /confirm delete/i }));
    await waitFor(() => {
      expect(onDeleted).toHaveBeenCalledTimes(1);
    });
  });

  it("shows not found for a missing or foreign item, without a retry button or repeat requests", async () => {
    const getMock = vi.fn().mockResolvedValue({
      error: {
        error: {
          code: "content.not_found",
          message: "Content not found.",
          details: {},
          request_id: "44444444-4444-4444-4444-444444444444",
        },
      },
    });
    const client: ContentItemApiClient = {
      GET: getMock as unknown as ContentItemApiClient["GET"],
      PATCH: vi.fn() as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };

    renderWithQuery(<ItemView contentId="22222222-2222-2222-2222-222222222222" client={client} />);

    expect(await screen.findByText(/could not be found/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /back to library/i })).toHaveAttribute(
      "href",
      "/library",
    );
    expect(screen.queryByRole("button", { name: /retry/i })).toBeNull();
    expect(getMock).toHaveBeenCalledTimes(1);
  });
});
