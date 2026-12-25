// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
  redirectToSignIn: vi.fn(),
  refreshAccessToken: vi.fn().mockResolvedValue(null),
  withSuppressAuthRedirect: <T,>(fn: () => Promise<T>) => fn(),
}));

import { RegenerateDialog } from "./RegenerateDialog";
import type { RegenerateApiClient } from "./useRegenerate";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type CredentialStatus = components["schemas"]["CredentialStatus"];
type ModelsOut = components["schemas"]["ModelsOut"];
type RegenerationDefaults = components["schemas"]["RegenerationDefaults"];

const KIT_1: BrandKitOut = {
  id: "kit-1",
  name: "Roastery",
  colors: [{ hex: "#112233", role: "primary", label: null }],
  fonts: {
    heading: { family: "Inter", fallback: "sans-serif" },
    body: { family: "Inter", fallback: "sans-serif" },
  },
  logos: [
    {
      kind: "primary",
      url: "https://example.test/logo.png",
      expires_at: "2026-12-20T12:00:00Z",
      mime_type: "image/png",
      width: 200,
      height: 200,
    },
  ],
  created_at: "2026-12-20T10:00:00Z",
  updated_at: "2026-12-20T10:00:00Z",
};

const MODELS: ModelsOut = {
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
    openai: {
      text: [
        {
          id: "fake-text-openai",
          display_name: "OpenAI Text",
          provider: "openai",
          kind: "text",
          aspect_ratios: [],
        },
      ],
      image: [
        {
          id: "fake-image-openai",
          display_name: "OpenAI Image",
          provider: "openai",
          kind: "image",
          aspect_ratios: ["4:5", "1:1"],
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

const DEFAULTS: RegenerationDefaults = {
  brand_kit_id: "kit-1",
  brand_kit_name: "Roastery",
  provider: "gemini",
  text_model: "fake-text-gemini",
  image_model: "fake-image-gemini",
  logo_overlay: { logo: "primary", position: "bottom_right" },
  image_retry_available: false,
};

function renderWithQuery(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>);
}

describe("RegenerateDialog", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders pre-filled fields, hides overlay and image model for Caption, and shows confirm summary", () => {
    renderWithQuery(
      <RegenerateDialog
        open
        contentId="item-1"
        defaults={DEFAULTS}
        brandKits={[KIT_1]}
        models={MODELS}
        credentials={CREDS}
        onCancel={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByLabelText(/^brand kit$/i)).toHaveValue("kit-1");
    expect(screen.getByLabelText(/^provider$/i)).toHaveValue("gemini");
    expect(screen.getByLabelText(/^text model$/i)).toHaveValue("fake-text-gemini");
    expect(screen.getByLabelText(/^image model$/i)).toHaveValue("fake-image-gemini");
    expect(screen.getByRole("checkbox", { name: /add a logo/i })).toBeChecked();
    expect(screen.getByText(/summary/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: /^caption$/i }));
    expect(screen.queryByLabelText(/^image model$/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /add a logo/i })).not.toBeInTheDocument();
  });

  it("shows loading, success with new version link, and error states", async () => {
    const { rerender } = renderWithQuery(
      <RegenerateDialog
        open
        contentId="item-1"
        defaults={DEFAULTS}
        brandKits={[KIT_1]}
        models={MODELS}
        credentials={CREDS}
        isLoadingSetup
        onCancel={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);

    const postMock = vi
      .fn()
      .mockResolvedValueOnce({
        data: {
          id: "gen-ok",
          status: "queued",
          stage: null,
          platform: "instagram",
          provider: "gemini",
          text_model: "fake-text-gemini",
          image_model: "fake-image-gemini",
          error: null,
          content_id: null,
          created_at: "2026-12-20T10:00:00Z",
          started_at: null,
          finished_at: null,
        },
      });
    const getMock = vi.fn().mockResolvedValueOnce({
      data: {
        id: "gen-ok",
        status: "succeeded",
        stage: null,
        platform: "instagram",
        provider: "gemini",
        text_model: "fake-text-gemini",
        image_model: "fake-image-gemini",
        error: null,
        content_id: "item-new-99",
        created_at: "2026-12-20T10:00:00Z",
        started_at: "2026-12-20T10:00:01Z",
        finished_at: "2026-12-20T10:00:03Z",
      },
    });
    const onSuccess = vi.fn();
    const client: RegenerateApiClient = {
      POST: postMock as unknown as RegenerateApiClient["POST"],
      GET: getMock as unknown as RegenerateApiClient["GET"],
    };

    rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RegenerateDialog
          open
          contentId="item-1"
          defaults={DEFAULTS}
          brandKits={[KIT_1]}
          models={MODELS}
          credentials={CREDS}
          client={client}
          onCancel={vi.fn()}
          onSuccess={onSuccess}
        />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: /confirm regenerate/i }));
    await waitFor(() => {
      expect(onSuccess).toHaveBeenCalledWith("item-new-99", "succeeded");
    });
    expect(screen.getByRole("link", { name: /view new version/i })).toHaveAttribute(
      "href",
      "/library/item-new-99",
    );
  });

  it("surfaces content.source_deleted error message when the job fails", async () => {
    const client: RegenerateApiClient = {
      POST: vi.fn().mockResolvedValueOnce({
        data: {
          id: "gen-del",
          status: "queued",
          stage: null,
          platform: "instagram",
          provider: "gemini",
          text_model: "fake-text-gemini",
          image_model: "fake-image-gemini",
          error: null,
          content_id: null,
          created_at: "2026-12-20T10:00:00Z",
          started_at: null,
          finished_at: null,
        },
      }) as unknown as RegenerateApiClient["POST"],
      GET: vi.fn().mockResolvedValueOnce({
        data: {
          id: "gen-del",
          status: "failed",
          stage: null,
          platform: "instagram",
          provider: "gemini",
          text_model: "fake-text-gemini",
          image_model: "fake-image-gemini",
          error: {
            code: "content.source_deleted",
            message: "The original post was deleted while this version was being made.",
            details: {},
            request_id: "11111111-1111-1111-1111-111111111111",
          },
          content_id: null,
          created_at: "2026-12-20T10:00:00Z",
          started_at: "2026-12-20T10:00:01Z",
          finished_at: "2026-12-20T10:00:02Z",
        },
      }) as unknown as RegenerateApiClient["GET"],
    };

    renderWithQuery(
      <RegenerateDialog
        open
        contentId="item-1"
        defaults={DEFAULTS}
        brandKits={[KIT_1]}
        models={MODELS}
        credentials={CREDS}
        client={client}
        onCancel={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /confirm regenerate/i }));
    expect(
      await screen.findByText(/original post was deleted while this version was being made/i),
    ).toBeInTheDocument();
  });

  it("requires selecting a Brand Kit when brand_kit_id is null (LIB-R10)", () => {
    renderWithQuery(
      <RegenerateDialog
        open
        contentId="item-1"
        defaults={{ ...DEFAULTS, brand_kit_id: null }}
        brandKits={[KIT_1]}
        models={MODELS}
        credentials={CREDS}
        onCancel={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    const kitSelect = screen.getByLabelText(/^brand kit$/i);
    expect(kitSelect).toHaveValue("");
    expect(kitSelect).toBeRequired();
    expect(screen.getByText(/original brand kit was deleted\. choose one\./i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /confirm regenerate/i })).toBeDisabled();

    fireEvent.change(kitSelect, { target: { value: "kit-1" } });
    expect(screen.getByRole("button", { name: /confirm regenerate/i })).toBeEnabled();
  });

  it.each([
    ["has no logos", []],
    ["lost the chosen logo", [{ ...KIT_1.logos[0]!, kind: "icon" as const }]],
  ])("drops the original logo and says so when the kit %s", async (_case, logos) => {
    const POST = vi.fn().mockResolvedValue({
      error: { error: { code: "x", message: "stop", details: {}, request_id: "r" } },
    });
    renderWithQuery(
      <RegenerateDialog
        open
        contentId="item-1"
        defaults={DEFAULTS}
        brandKits={[{ ...KIT_1, logos }]}
        models={MODELS}
        credentials={CREDS}
        client={{ POST, GET: vi.fn() } as unknown as RegenerateApiClient}
        onCancel={vi.fn()}
        onSuccess={vi.fn()}
      />,
    );

    expect(screen.getByRole("checkbox", { name: /add a logo/i })).not.toBeChecked();
    expect(screen.getByText(/original logo is no longer in this brand kit/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /confirm regenerate/i }));
    await waitFor(() => expect(POST).toHaveBeenCalledTimes(1));
    expect(POST.mock.calls[0]?.[1].body.logo_overlay).toBeNull();
  });
});
