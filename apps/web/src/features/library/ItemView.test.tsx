// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
  redirectToSignIn: vi.fn(),
  refreshAccessToken: vi.fn().mockResolvedValue(null),
  withSuppressAuthRedirect: <T,>(fn: () => Promise<T>) => fn(),
}));

import { ItemView } from "./ItemView";
import type { ContentItemApiClient } from "./useContentItem";
import type { RegenerateApiClient } from "./useRegenerate";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type ContentItemOut = components["schemas"]["ContentItemOut"];
type CredentialStatus = components["schemas"]["CredentialStatus"];
type ModelsOut = components["schemas"]["ModelsOut"];

const SAMPLE_KIT: BrandKitOut = {
  id: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
  name: "Roastery",
  colors: [{ hex: "#112233", role: "primary", label: null }],
  fonts: {
    heading: { family: "Inter", fallback: "sans-serif" },
    body: { family: "Inter", fallback: "sans-serif" },
  },
  logos: [],
  created_at: "2026-12-15T10:00:00Z",
  updated_at: "2026-12-15T10:00:00Z",
};

const SAMPLE_MODELS: ModelsOut = {
  providers: {
    gemini: {
      text: [
        {
          id: "fake-text-gemini",
          display_name: "Gemini Text",
          provider: "gemini",
          kind: "text",
          aspect_ratios: [],
        },
      ],
      image: [
        {
          id: "fake-image-gemini",
          display_name: "Gemini Image",
          provider: "gemini",
          kind: "image",
          aspect_ratios: ["4:5", "1:1"],
        },
      ],
    },
    openai: { text: [], image: [] },
  },
};

const SAMPLE_CREDS: CredentialStatus[] = [
  {
    provider: "gemini",
    configured: true,
    status: "valid",
    key_hint: "…1234",
    last_verified_at: null,
    last_error_code: null,
  },
];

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
    versions: [
      {
        id: "22222222-2222-2222-2222-222222222222",
        created_at: "2026-12-15T10:00:00Z",
        source_content_id: null,
      },
    ],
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
    expect(await screen.findByRole("alert")).toHaveTextContent(/Something went wrong\. Try again\..*Reference: \S+/);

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
    expect(await screen.findByLabelText(/blocked copying/i)).toBeInTheDocument();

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
    expect(await screen.findByRole("alert")).toHaveTextContent(/Something went wrong\. Try again\. Reference: 88888888/);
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

  it("opens Regenerate dialog and swaps to the new version on success", async () => {
    const original = makeDetail();
    const regenerated = makeDetail({
      id: "33333333-3333-3333-3333-333333333333",
      source_content_id: original.id,
      caption: "Brand new regenerated caption",
      versions: [
        { id: original.id, created_at: original.created_at, source_content_id: null },
        { id: "33333333-3333-3333-3333-333333333333", created_at: "2026-12-15T10:05:00Z", source_content_id: original.id },
      ],
    });
    const getMock = vi.fn().mockImplementation(async (_path, init) => {
      const requestedId = init?.params?.path?.content_id;
      return { data: requestedId === regenerated.id ? regenerated : original };
    });
    const client: ContentItemApiClient = {
      GET: getMock as unknown as ContentItemApiClient["GET"],
      PATCH: vi.fn() as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };
    const regenClient: RegenerateApiClient = {
      POST: vi.fn().mockResolvedValueOnce({
        data: {
          id: "gen-r1",
          status: "queued",
          stage: null,
          platform: "instagram",
          provider: "gemini",
          text_model: "fake-text-gemini",
          image_model: "fake-image-gemini",
          error: null,
          content_id: null,
          created_at: "2026-12-15T10:05:00Z",
          started_at: null,
          finished_at: null,
        },
      }) as unknown as RegenerateApiClient["POST"],
      GET: vi.fn().mockResolvedValueOnce({
        data: {
          id: "gen-r1",
          status: "succeeded",
          stage: null,
          platform: "instagram",
          provider: "gemini",
          text_model: "fake-text-gemini",
          image_model: "fake-image-gemini",
          error: null,
          content_id: regenerated.id,
          created_at: "2026-12-15T10:05:00Z",
          started_at: "2026-12-15T10:05:01Z",
          finished_at: "2026-12-15T10:05:02Z",
        },
      }) as unknown as RegenerateApiClient["GET"],
    };

    renderWithQuery(
      <ItemView
        contentId={original.id}
        client={client}
        regenerateClient={regenClient}
        brandKits={[SAMPLE_KIT]}
        models={SAMPLE_MODELS}
        credentials={SAMPLE_CREDS}
      />,
    );

    fireEvent.click(await screen.findByRole("button", { name: /^regenerate$/i }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /confirm regenerate/i }));

    await waitFor(() => {
      expect(screen.getByLabelText(/caption/i)).toHaveValue("Brand new regenerated caption");
    });
    expect(screen.getByRole("navigation", { name: /version history/i })).toBeInTheDocument();
  });

  it("shows Retry image only when available, locks selection when valid, and posts scope=image", async () => {
    const partial = makeDetail({
      image_url: null,
      download_url: null,
      image_width: null,
      image_height: null,
      regeneration: {
        brand_kit_id: SAMPLE_KIT.id,
        brand_kit_name: SAMPLE_KIT.name,
        provider: "gemini",
        text_model: "fake-text-gemini",
        image_model: "fake-image-gemini",
        logo_overlay: null,
        image_retry_available: true,
      },
    });
    const postMock = vi.fn().mockResolvedValueOnce({
      data: {
        id: "gen-retry",
        status: "queued",
        stage: null,
        platform: "instagram",
        provider: "gemini",
        text_model: "fake-text-gemini",
        image_model: "fake-image-gemini",
        error: null,
        content_id: null,
        created_at: "2026-12-15T10:06:00Z",
        started_at: null,
        finished_at: null,
      },
    });
    const client: ContentItemApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: partial }) as unknown as ContentItemApiClient["GET"],
      PATCH: vi.fn() as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };
    const regenClient: RegenerateApiClient = {
      POST: postMock as unknown as RegenerateApiClient["POST"],
      GET: vi.fn().mockResolvedValueOnce({
        data: {
          id: "gen-retry",
          status: "running",
          stage: "image",
          platform: "instagram",
          provider: "gemini",
          text_model: "fake-text-gemini",
          image_model: "fake-image-gemini",
          error: null,
          content_id: null,
          created_at: "2026-12-15T10:06:00Z",
          started_at: "2026-12-15T10:06:01Z",
          finished_at: null,
        },
      }) as unknown as RegenerateApiClient["GET"],
    };

    renderWithQuery(
      <ItemView
        contentId={partial.id}
        client={client}
        regenerateClient={regenClient}
        brandKits={[SAMPLE_KIT]}
        models={SAMPLE_MODELS}
        credentials={SAMPLE_CREDS}
      />,
    );

    fireEvent.click(await screen.findByRole("button", { name: /retry image/i }));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(/roastery/i);
    expect(dialog).toHaveTextContent(/fake-image-gemini/i);
    expect(screen.queryByRole("radio", { name: /^caption$/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /confirm retry image/i }));
    await waitFor(() => {
      expect(postMock).toHaveBeenCalledWith("/api/v1/content/{content_id}/regenerate", {
        params: { path: { content_id: partial.id } },
        body: {
          scope: "image",
          brand_kit_id: SAMPLE_KIT.id,
          provider: "gemini",
          text_model: "fake-text-gemini",
          image_model: "fake-image-gemini",
          logo_overlay: null,
        },
        headers: expect.objectContaining({ "Idempotency-Key": expect.any(String) }),
      });
    });
  });

  it("opens full RegenerateDialog with scope Image when kit is gone or model is disabled", async () => {
    const partial = makeDetail({
      image_url: null,
      download_url: null,
      image_width: null,
      image_height: null,
      regeneration: {
        brand_kit_id: null,
        brand_kit_name: "Deleted Kit",
        provider: "gemini",
        text_model: "fake-text-gemini",
        image_model: "disabled-image-model",
        logo_overlay: null,
        image_retry_available: true,
      },
    });
    const client: ContentItemApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: partial }) as unknown as ContentItemApiClient["GET"],
      PATCH: vi.fn() as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };

    renderWithQuery(
      <ItemView
        contentId={partial.id}
        client={client}
        brandKits={[SAMPLE_KIT]}
        models={SAMPLE_MODELS}
        credentials={SAMPLE_CREDS}
      />,
    );

    fireEvent.click(await screen.findByRole("button", { name: /retry image/i }));
    expect(screen.getByRole("radio", { name: /^image$/i })).toBeChecked();
    expect(screen.getByText(/original brand kit was deleted/i)).toBeInTheDocument();
  });

  it("opens the full dialog for Retry image when the original text model is disabled", async () => {
    const partial = makeDetail({
      image_url: null,
      download_url: null,
      image_width: null,
      image_height: null,
      regeneration: {
        brand_kit_id: SAMPLE_KIT.id,
        brand_kit_name: SAMPLE_KIT.name,
        provider: "gemini",
        text_model: "disabled-text-model",
        image_model: "fake-image-gemini",
        logo_overlay: null,
        image_retry_available: true,
      },
    });
    const client: ContentItemApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: partial }) as unknown as ContentItemApiClient["GET"],
      PATCH: vi.fn() as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };

    renderWithQuery(
      <ItemView
        contentId={partial.id}
        client={client}
        brandKits={[SAMPLE_KIT]}
        models={SAMPLE_MODELS}
        credentials={SAMPLE_CREDS}
      />,
    );

    fireEvent.click(await screen.findByRole("button", { name: /retry image/i }));
    expect(screen.getByRole("radio", { name: /^image$/i })).toBeChecked();
    expect(
      screen.queryByRole("button", { name: /confirm retry image/i }),
    ).not.toBeInTheDocument();
  });

  it("hides Retry image when image_retry_available is false", async () => {
    const detail = makeDetail();
    const client: ContentItemApiClient = {
      GET: vi.fn().mockResolvedValueOnce({ data: detail }) as unknown as ContentItemApiClient["GET"],
      PATCH: vi.fn() as unknown as ContentItemApiClient["PATCH"],
      DELETE: vi.fn() as unknown as ContentItemApiClient["DELETE"],
    };
    renderWithQuery(<ItemView contentId={detail.id} client={client} />);
    await screen.findByRole("button", { name: /^regenerate$/i });
    expect(screen.queryByRole("button", { name: /retry image/i })).not.toBeInTheDocument();
  });
});
