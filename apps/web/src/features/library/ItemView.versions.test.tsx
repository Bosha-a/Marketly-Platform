// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
  redirectToSignIn: vi.fn(),
  refreshAccessToken: vi.fn().mockResolvedValue(null),
  withSuppressAuthRedirect: <T,>(fn: () => Promise<T>) => fn(),
}));

import { ItemView } from "./ItemView";
import type { ContentItemApiClient, ContentItemOut } from "./useContentItem";
import type { GenerationOut, RegenerateApiClient } from "./useRegenerate";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type CredentialStatus = components["schemas"]["CredentialStatus"];
type ModelsOut = components["schemas"]["ModelsOut"];

const V1 = "11111111-1111-4111-8111-111111111111";
const V2 = "22222222-2222-4222-8222-222222222222";
const FONT = { family: "Inter", fallback: "sans-serif" as const };
const AT = "2026-12-15T10:00:00Z";

const KIT: BrandKitOut = {
  id: "kit-1",
  name: "Roastery",
  colors: [{ hex: "#112233", role: "primary", label: null }],
  fonts: { heading: FONT, body: FONT },
  logos: [],
  created_at: AT,
  updated_at: AT,
};
const MODELS: ModelsOut = {
  providers: {
    gemini: {
      text: [
        { id: "text-1", display_name: "Text", provider: "gemini", kind: "text", aspect_ratios: [] },
      ],
      image: [
        {
          id: "image-1",
          display_name: "Image",
          provider: "gemini",
          kind: "image",
          aspect_ratios: ["4:5"],
        },
      ],
    },
  },
};
const CREDS: CredentialStatus[] = [
  {
    provider: "gemini",
    configured: true,
    status: "valid",
    key_hint: "…1234",
    last_verified_at: null,
    last_error_code: null,
  },
];

function makeItem(id: string, caption: string): ContentItemOut {
  return {
    id,
    generation_id: `gen-of-${id}`,
    source_content_id: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "text-1",
    image_model: "image-1",
    caption,
    original_caption: caption,
    hashtags: [],
    image_url: null,
    download_url: null,
    image_width: null,
    image_height: null,
    brand_kit_snapshot: {
      id: KIT.id,
      name: KIT.name,
      colors: KIT.colors,
      fonts: KIT.fonts,
      logo_kinds: [],
    },
    is_favorite: false,
    versions: [
      { id: V1, created_at: AT, source_content_id: null },
      { id: V2, created_at: AT, source_content_id: V1 },
    ],
    created_at: AT,
    updated_at: AT,
    regeneration: {
      brand_kit_id: KIT.id,
      brand_kit_name: KIT.name,
      provider: "gemini",
      text_model: "text-1",
      image_model: "image-1",
      logo_overlay: null,
      image_retry_available: false,
    },
  };
}

function makeGeneration(overrides: Partial<GenerationOut> = {}): GenerationOut {
  return {
    id: "gen-new",
    status: "queued",
    stage: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "text-1",
    image_model: "image-1",
    error: null,
    content_id: null,
    created_at: AT,
    started_at: null,
    finished_at: null,
    ...overrides,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}

type PatchInit = { params: { path: { content_id: string } }; body: Record<string, unknown> };

function setup(options: { PATCH?: unknown; job?: Promise<unknown> } = {}) {
  const items: Record<string, ContentItemOut> = {
    [V1]: makeItem(V1, "First caption"),
    [V2]: makeItem(V2, "Second caption"),
  };
  const client = {
    GET: vi.fn(async (_path: string, init: PatchInit) => ({
      data: items[init.params.path.content_id],
    })),
    PATCH: options.PATCH ?? vi.fn(),
    DELETE: vi.fn(),
  } as unknown as ContentItemApiClient;
  const regenerateClient = {
    POST: vi.fn().mockResolvedValue({ data: makeGeneration() }),
    GET: vi.fn(() => options.job ?? new Promise(() => undefined)),
  } as unknown as RegenerateApiClient;
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <ItemView
        contentId={V1}
        client={client}
        regenerateClient={regenerateClient}
        brandKits={[KIT]}
        models={MODELS}
        credentials={CREDS}
      />
    </QueryClientProvider>,
  );
}

async function startRegeneration() {
  fireEvent.click(await screen.findByRole("button", { name: /^regenerate$/i }));
  fireEvent.click(screen.getByRole("button", { name: /confirm regenerate/i }));
  await screen.findByRole("button", { name: /^close$/i });
}

const captionBox = () => screen.getByLabelText("Caption");

describe("ItemView versions", () => {
  afterEach(() => {
    cleanup();
  });

  it("saves a queued caption to its own version after the user opens another one", async () => {
    const favorite = deferred<unknown>();
    const PATCH = vi
      .fn()
      .mockReturnValueOnce(favorite.promise)
      .mockResolvedValueOnce({ data: makeItem(V1, "Edited first") });
    setup({ PATCH });

    fireEvent.change(await screen.findByLabelText("Caption"), { target: { value: "Edited first" } });
    fireEvent.click(screen.getByRole("button", { name: "Favorite" }));
    await waitFor(() => expect(PATCH).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: /save caption/i }));
    await screen.findByRole("button", { name: /saving/i });

    fireEvent.click(screen.getByRole("link", { name: "Version 2" }));
    await waitFor(() => expect(captionBox()).toHaveValue("Second caption"));
    // Version 2 has nothing being saved.
    await waitFor(() => expect(captionBox()).toBeEnabled());

    await act(async () => {
      favorite.resolve({ data: { ...makeItem(V1, "First caption"), is_favorite: true } });
    });
    await waitFor(() => expect(PATCH).toHaveBeenCalledTimes(2));
    const save = PATCH.mock.calls[1]?.[1] as PatchInit;
    expect(save.params.path.content_id).toBe(V1);
    expect(save.body).toEqual({ caption: "Edited first" });
    expect(captionBox()).toHaveValue("Second caption");
  });

  it("does not show one version's caption error on another version", async () => {
    const PATCH = vi.fn().mockResolvedValue({
      error: {
        error: {
          code: "validation.failed",
          message: "Some fields are invalid.",
          details: { fields: { caption: "Caption is too long." } },
          request_id: "r",
        },
      },
    });
    setup({ PATCH });
    fireEvent.click(await screen.findByRole("button", { name: /save caption/i }));
    expect(await screen.findByText("Caption is too long.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: "Version 2" }));
    await waitFor(() => expect(captionBox()).toHaveValue("Second caption"));
    await waitFor(() => expect(screen.queryByText("Caption is too long.")).toBeNull());
    expect(captionBox()).toHaveAttribute("aria-invalid", "false");
  });

  it("offers the new version instead of jumping to it when the dialog was closed", async () => {
    const job = deferred<unknown>();
    setup({ job: job.promise });
    await startRegeneration();
    fireEvent.click(screen.getByRole("button", { name: /^close$/i }));
    fireEvent.change(captionBox(), { target: { value: "Unsaved draft" } });

    await act(async () => {
      job.resolve({ data: makeGeneration({ status: "succeeded", content_id: V2 }) });
    });

    const open = await screen.findByRole("button", { name: /open new version/i });
    expect(captionBox()).toHaveValue("Unsaved draft");
    fireEvent.click(open);
    await waitFor(() => expect(captionBox()).toHaveValue("Second caption"));
    expect(screen.queryByRole("button", { name: /open new version/i })).toBeNull();
  });

  it("does not discard a caption draft typed before the dialog was opened", async () => {
    setup({
      job: Promise.resolve({ data: makeGeneration({ status: "succeeded", content_id: V2 }) }),
    });
    fireEvent.change(await screen.findByLabelText("Caption"), { target: { value: "My draft" } });
    await startRegeneration();

    expect(await screen.findByRole("button", { name: /open new version/i })).toBeInTheDocument();
    expect(captionBox()).toHaveValue("My draft");
  });

  it("keeps the dialog open with the reason when only the caption was saved", async () => {
    setup({
      job: Promise.resolve({
        data: makeGeneration({
          status: "partially_succeeded",
          content_id: V2,
          error: { code: "provider.quota_exceeded", message: "Your quota ran out.", request_id: "r" },
        }),
      }),
    });
    await startRegeneration();

    expect(await screen.findByText("Caption saved. The image failed.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /view new version/i })).toHaveAttribute(
      "href",
      `/library/${V2}`,
    );
    expect(captionBox()).toHaveValue("First caption");
  });
});
