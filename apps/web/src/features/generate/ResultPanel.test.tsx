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

import { ResultPanel, type ContentApiClient } from "./ResultPanel";

type GenerationOut = components["schemas"]["GenerationOut"];
type ContentItemOut = components["schemas"]["ContentItemOut"];

function makeGeneration(overrides: Partial<GenerationOut> = {}): GenerationOut {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    status: "succeeded",
    stage: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "fake-text-gemini",
    image_model: "fake-image-gemini",
    error: null,
    content_id: "22222222-2222-2222-2222-222222222222",
    created_at: "2026-12-14T10:00:00Z",
    started_at: "2026-12-14T10:00:01Z",
    finished_at: "2026-12-14T10:00:05Z",
    ...overrides,
  };
}

function makeContent(overrides: Partial<ContentItemOut> = {}): ContentItemOut {
  return {
    id: "22222222-2222-2222-2222-222222222222",
    generation_id: "11111111-1111-1111-1111-111111111111",
    source_content_id: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "fake-text-gemini",
    image_model: "fake-image-gemini",
    caption: "إطلاق قهوة الصباح الجديدة اليوم.",
    original_caption: "إطلاق قهوة الصباح الجديدة اليوم.",
    hashtags: ["#قهوة", "#صباح_الخير"],
    image_url: "https://example.test/signed.png",
    download_url: "https://example.test/download.png",
    image_width: 1024,
    image_height: 1024,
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
    created_at: "2026-12-14T10:00:05Z",
    updated_at: "2026-12-14T10:00:05Z",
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

function renderWithQuery(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  );
}

describe("ResultPanel", () => {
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

  it("renders Arabic caption and hashtags with dir=auto, copies combined text, and links to library", async () => {
    const content = makeContent();
    const client: ContentApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: content }) as unknown as ContentApiClient["GET"],
    };

    renderWithQuery(<ResultPanel generation={makeGeneration()} client={client} />);

    const caption = await screen.findByText(content.caption);
    expect(caption).toHaveAttribute("dir", "auto");

    const tag = screen.getByText("#قهوة");
    expect(tag.closest("[dir]")).toHaveAttribute("dir", "auto");

    const libraryLink = screen.getByRole("link", { name: /open in library/i });
    expect(libraryLink).toHaveAttribute("href", `/library/${content.id}`);

    fireEvent.click(screen.getByRole("button", { name: /copy/i }));
    await waitFor(() => {
      expect(writeTextMock).toHaveBeenCalledWith(
        "إطلاق قهوة الصباح الجديدة اليوم.\n\n#قهوة #صباح_الخير",
      );
    });
  });

  it("shows caption and disabled Retry image (Coming soon) on partially_succeeded", async () => {
    const content = makeContent({
      caption: "Caption saved cleanly.",
      hashtags: ["#launch"],
      image_url: null,
      download_url: null,
      image_width: null,
      image_height: null,
    });
    const client: ContentApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: content }) as unknown as ContentApiClient["GET"],
    };

    renderWithQuery(
      <ResultPanel
        generation={makeGeneration({
          status: "partially_succeeded",
          error: {
            code: "provider.unavailable",
            message: "Your provider is unavailable right now. Try again later.",
            details: {},
            request_id: "55555555-5555-5555-5555-555555555555",
          },
        })}
        client={client}
      />,
    );

    expect(await screen.findByText("Caption saved cleanly.")).toBeInTheDocument();
    const retryBtn = screen.getByRole("button", { name: /retry image/i });
    expect(retryBtn).toBeDisabled();
    expect(screen.getByText(/coming soon/i)).toBeInTheDocument();
  });

  it("tells the user when copying to the clipboard fails", async () => {
    writeTextMock.mockRejectedValueOnce(new Error("NotAllowedError"));
    const client: ContentApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: makeContent() }) as unknown as ContentApiClient["GET"],
    };

    renderWithQuery(<ResultPanel generation={makeGeneration()} client={client} />);

    fireEvent.click(await screen.findByRole("button", { name: /copy/i }));

    expect(await screen.findByText(/couldn.t copy/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^copied$/i })).not.toBeInTheDocument();
  });
});
