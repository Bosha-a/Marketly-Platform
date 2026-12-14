// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

vi.mock("@/lib/api", () => ({
  api: {},
  refreshAccessToken: vi.fn(),
  redirectToSignIn: vi.fn(),
  withSuppressAuthRedirect: async <T,>(fn: () => Promise<T>) => fn(),
}));

import { redirectToSignIn } from "@/lib/api";

import { GenerateForm, type GenerateFormApiClient } from "./GenerateForm";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type CredentialStatus = components["schemas"]["CredentialStatus"];
type ModelsOut = components["schemas"]["ModelsOut"];
type GenerationOut = components["schemas"]["GenerationOut"];

const KIT_1: BrandKitOut = {
  id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  name: "Roastery Brand",
  colors: [{ hex: "#112233", role: "primary", label: null }],
  fonts: {
    heading: { family: "Inter", fallback: "sans-serif" },
    body: { family: "Inter", fallback: "sans-serif" },
  },
  logos: [],
  created_at: "2026-12-14T10:00:00Z",
  updated_at: "2026-12-14T10:00:00Z",
};

const MODELS: ModelsOut = {
  providers: {
    gemini: {
      text: [
        {
          id: "fake-text-gemini",
          provider: "gemini",
          kind: "text",
          display_name: "Fake Gemini Text",
          aspect_ratios: [],
        },
      ],
      image: [
        {
          id: "fake-image-gemini",
          provider: "gemini",
          kind: "image",
          display_name: "Fake Gemini Image",
          aspect_ratios: ["1:1", "4:5", "1.91:1"],
        },
      ],
    },
    openai: {
      text: [
        {
          id: "fake-text-openai",
          provider: "openai",
          kind: "text",
          display_name: "Fake OpenAI Text",
          aspect_ratios: [],
        },
      ],
      image: [
        {
          id: "fake-image-openai",
          provider: "openai",
          kind: "image",
          display_name: "Fake OpenAI Image",
          aspect_ratios: ["1:1", "4:5", "1.91:1"],
        },
      ],
    },
  },
};

const GEMINI_ONLY_VALID: CredentialStatus[] = [
  {
    provider: "gemini",
    configured: true,
    key_hint: "…ok12",
    status: "valid",
    last_verified_at: "2026-12-14T10:00:00Z",
    last_error_code: null,
  },
  {
    provider: "openai",
    configured: false,
    key_hint: null,
    status: null,
    last_verified_at: null,
    last_error_code: null,
  },
];

function makeCreatedGeneration(): GenerationOut {
  return {
    id: "99999999-9999-9999-9999-999999999999",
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
  };
}

describe("GenerateForm", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
    cleanup();
  });

  it("shows empty state with Create a Brand Kit link and no submit when user has no kits", () => {
    render(
      <GenerateForm
        brandKits={[]}
        credentials={GEMINI_ONLY_VALID}
        models={MODELS}
        onSubmitted={vi.fn()}
      />,
    );

    const link = screen.getByRole("link", { name: /create a brand kit/i });
    expect(link).toHaveAttribute("href", "/brand-kits/new");
    expect(screen.queryByRole("button", { name: /generate/i })).not.toBeInTheDocument();
  });

  it("disables submit without kit, platform, or models and lists only valid providers with API keys link", () => {
    render(
      <GenerateForm
        brandKits={[KIT_1]}
        credentials={GEMINI_ONLY_VALID}
        models={MODELS}
        onSubmitted={vi.fn()}
      />,
    );

    const submit = screen.getByRole("button", { name: /generate/i });
    expect(submit).toBeDisabled();

    // Only Gemini has a valid credential; OpenAI is omitted and a link to Settings -> API keys is shown.
    const providerSelect = screen.getByLabelText(/^provider$/i) as HTMLSelectElement;
    const providerValues = Array.from(providerSelect.options).map((o) => o.value);
    expect(providerValues).toContain("gemini");
    expect(providerValues).not.toContain("openai");
    expect(screen.getByRole("link", { name: /api keys/i })).toHaveAttribute(
      "href",
      "/settings/api-keys",
    );

    // Fill kit, platform, provider, text model, image model -> submit enables.
    fireEvent.change(screen.getByLabelText(/brand kit/i), { target: { value: KIT_1.id } });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/platform/i), { target: { value: "instagram" } });
    expect(submit).toBeDisabled();

    fireEvent.change(providerSelect, { target: { value: "gemini" } });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/text model/i), {
      target: { value: "fake-text-gemini" },
    });
    expect(submit).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/image model/i), {
      target: { value: "fake-image-gemini" },
    });
    expect(submit).toBeEnabled();
  });

  it("enforces brief length (10-2000) and call to action (<=120)", async () => {
    const postMock = vi.fn();
    const client: GenerateFormApiClient = {
      POST: postMock as unknown as GenerateFormApiClient["POST"],
    };

    render(
      <GenerateForm
        brandKits={[KIT_1]}
        credentials={GEMINI_ONLY_VALID}
        models={MODELS}
        client={client}
        onSubmitted={vi.fn()}
      />,
    );

    fireEvent.change(screen.getByLabelText(/brand kit/i), { target: { value: KIT_1.id } });
    fireEvent.change(screen.getByLabelText(/platform/i), { target: { value: "instagram" } });
    fireEvent.change(screen.getByLabelText(/^provider$/i), { target: { value: "gemini" } });
    fireEvent.change(screen.getByLabelText(/text model/i), {
      target: { value: "fake-text-gemini" },
    });
    fireEvent.change(screen.getByLabelText(/image model/i), {
      target: { value: "fake-image-gemini" },
    });

    fireEvent.change(screen.getByLabelText(/brief/i), { target: { value: "too short" } });
    fireEvent.change(screen.getByLabelText(/call to action/i), {
      target: { value: "x".repeat(121) },
    });

    fireEvent.submit(screen.getByRole("button", { name: /generate/i }).closest("form")!);

    expect(await screen.findByText(/at least 10 characters/i)).toBeInTheDocument();
    expect(screen.getByText(/120 characters or fewer/i)).toBeInTheDocument();
    expect(postMock).not.toHaveBeenCalled();
  });

  it("posts once on double click with a single Idempotency-Key", async () => {
    let resolvePost!: (val: { data: GenerationOut; response: Response }) => void;
    const postMock = vi.fn<GenerateFormApiClient["POST"]>(
      () =>
        new Promise<{ data: GenerationOut; response: Response }>((resolve) => {
          resolvePost = resolve;
        }),
    );
    const client: GenerateFormApiClient = {
      POST: postMock,
    };
    const onSubmitted = vi.fn();

    render(
      <GenerateForm
        brandKits={[KIT_1]}
        credentials={GEMINI_ONLY_VALID}
        models={MODELS}
        client={client}
        onSubmitted={onSubmitted}
      />,
    );

    fireEvent.change(screen.getByLabelText(/brand kit/i), { target: { value: KIT_1.id } });
    fireEvent.change(screen.getByLabelText(/platform/i), { target: { value: "instagram" } });
    fireEvent.change(screen.getByLabelText(/^provider$/i), { target: { value: "gemini" } });
    fireEvent.change(screen.getByLabelText(/text model/i), {
      target: { value: "fake-text-gemini" },
    });
    fireEvent.change(screen.getByLabelText(/image model/i), {
      target: { value: "fake-image-gemini" },
    });
    fireEvent.change(screen.getByLabelText(/brief/i), {
      target: { value: "Launch our seasonal espresso blend this weekend." },
    });

    const submit = screen.getByRole("button", { name: /generate/i });
    fireEvent.click(submit);
    fireEvent.click(submit);

    expect(postMock).toHaveBeenCalledTimes(1);
    const firstCallInit = postMock.mock.calls[0]?.[1];
    expect(firstCallInit?.headers["Idempotency-Key"]).toBeTruthy();

    resolvePost({
      data: makeCreatedGeneration(),
      response: new Response(null, { status: 202 }),
    });

    await waitFor(() => {
      expect(onSubmitted).toHaveBeenCalledTimes(1);
    });
  });

  it("refreshes session and retries once with the same Idempotency-Key on 401 auth.token_expired", async () => {
    const refreshMock = vi.fn().mockResolvedValueOnce("fresh-jwt");
    const postMock = vi
      .fn<GenerateFormApiClient["POST"]>()
      .mockResolvedValueOnce({
        error: {
          error: {
            code: "auth.token_expired",
            message: "Your session has expired. Sign in again.",
            details: {},
            request_id: "44444444-4444-4444-4444-444444444444",
          },
        },
        response: new Response(null, { status: 401 }),
      })
      .mockResolvedValueOnce({
        data: makeCreatedGeneration(),
        response: new Response(null, { status: 202 }),
      });

    const client: GenerateFormApiClient = {
      POST: postMock,
    };
    const onSubmitted = vi.fn();

    render(
      <GenerateForm
        brandKits={[KIT_1]}
        credentials={GEMINI_ONLY_VALID}
        models={MODELS}
        client={client}
        refreshToken={refreshMock}
        onSubmitted={onSubmitted}
      />,
    );

    fireEvent.change(screen.getByLabelText(/brand kit/i), { target: { value: KIT_1.id } });
    fireEvent.change(screen.getByLabelText(/platform/i), { target: { value: "instagram" } });
    fireEvent.change(screen.getByLabelText(/^provider$/i), { target: { value: "gemini" } });
    fireEvent.change(screen.getByLabelText(/text model/i), {
      target: { value: "fake-text-gemini" },
    });
    fireEvent.change(screen.getByLabelText(/image model/i), {
      target: { value: "fake-image-gemini" },
    });
    fireEvent.change(screen.getByLabelText(/brief/i), {
      target: { value: "Launch our seasonal espresso blend this weekend." },
    });

    fireEvent.click(screen.getByRole("button", { name: /generate/i }));

    await waitFor(() => {
      expect(onSubmitted).toHaveBeenCalledTimes(1);
    });
    expect(refreshMock).toHaveBeenCalledTimes(1);
    expect(postMock).toHaveBeenCalledTimes(2);

    const key1 = (postMock.mock.calls[0]?.[1] as { headers?: Record<string, string> }).headers?.[
      "Idempotency-Key"
    ];
    const key2 = (postMock.mock.calls[1]?.[1] as { headers?: Record<string, string> }).headers?.[
      "Idempotency-Key"
    ];
    expect(key1).toBeTruthy();
    expect(key2).toBe(key1);
  });

  function fillValidForm() {
    fireEvent.change(screen.getByLabelText(/brand kit/i), { target: { value: KIT_1.id } });
    fireEvent.change(screen.getByLabelText(/platform/i), { target: { value: "instagram" } });
    fireEvent.change(screen.getByLabelText(/^provider$/i), { target: { value: "gemini" } });
    fireEvent.change(screen.getByLabelText(/text model/i), {
      target: { value: "fake-text-gemini" },
    });
    fireEvent.change(screen.getByLabelText(/image model/i), {
      target: { value: "fake-image-gemini" },
    });
    fireEvent.change(screen.getByLabelText(/brief/i), {
      target: { value: "Launch our seasonal espresso blend this weekend." },
    });
  }

  it("shows an error and re-enables submit when the request fails at the network level", async () => {
    const postMock = vi
      .fn<GenerateFormApiClient["POST"]>()
      .mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const onSubmitted = vi.fn();

    render(
      <GenerateForm
        brandKits={[KIT_1]}
        credentials={GEMINI_ONLY_VALID}
        models={MODELS}
        client={{ POST: postMock }}
        onSubmitted={onSubmitted}
      />,
    );
    fillValidForm();
    fireEvent.click(screen.getByRole("button", { name: /generate/i }));

    expect(await screen.findByText(/couldn.t reach the server/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /generate/i })).toBeEnabled();
    expect(onSubmitted).not.toHaveBeenCalled();
  });

  it("redirects to sign-in exactly once when the session refresh fails", async () => {
    const refreshMock = vi.fn().mockResolvedValueOnce(null);
    const postMock = vi.fn<GenerateFormApiClient["POST"]>().mockResolvedValueOnce({
      error: {
        error: {
          code: "auth.token_expired",
          message: "Your session has expired. Sign in again.",
          details: {},
          request_id: "44444444-4444-4444-4444-444444444444",
        },
      },
      response: new Response(null, { status: 401 }),
    });

    render(
      <GenerateForm
        brandKits={[KIT_1]}
        credentials={GEMINI_ONLY_VALID}
        models={MODELS}
        client={{ POST: postMock }}
        refreshToken={refreshMock}
        onSubmitted={vi.fn()}
      />,
    );
    fillValidForm();
    fireEvent.click(screen.getByRole("button", { name: /generate/i }));

    await waitFor(() => {
      expect(redirectToSignIn).toHaveBeenCalledTimes(1);
    });
    expect(postMock).toHaveBeenCalledTimes(1);
  });

  describe("logo overlay (feature 011)", () => {
    const KIT_WITH_LOGO: BrandKitOut = {
      ...KIT_1,
      id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
      name: "Bakery Brand",
      logos: [
        {
          kind: "primary",
          url: "https://example.test/primary.png",
          expires_at: "2026-12-14T11:00:00Z",
          mime_type: "image/png",
          width: 200,
          height: 200,
        } as BrandKitOut["logos"][number],
      ],
    };

    function renderWithLogoKit(postMock: GenerateFormApiClient["POST"]) {
      render(
        <GenerateForm
          brandKits={[KIT_1, KIT_WITH_LOGO]}
          credentials={GEMINI_ONLY_VALID}
          models={MODELS}
          client={{ POST: postMock }}
          onSubmitted={vi.fn()}
        />,
      );
      fireEvent.change(screen.getByLabelText(/brand kit/i), {
        target: { value: KIT_WITH_LOGO.id },
      });
      fireEvent.change(screen.getByLabelText(/platform/i), { target: { value: "instagram" } });
      fireEvent.change(screen.getByLabelText(/^provider$/i), { target: { value: "gemini" } });
      fireEvent.change(screen.getByLabelText(/text model/i), {
        target: { value: "fake-text-gemini" },
      });
      fireEvent.change(screen.getByLabelText(/image model/i), {
        target: { value: "fake-image-gemini" },
      });
      fireEvent.change(screen.getByLabelText(/brief/i), {
        target: { value: "Autumn pastry boxes are back this weekend." },
      });
    }

    function postedBody(postMock: ReturnType<typeof vi.fn>): Record<string, unknown> {
      const init = postMock.mock.calls[0]?.[1] as { body?: Record<string, unknown> };
      return init.body ?? {};
    }

    function created() {
      return { data: makeCreatedGeneration(), response: new Response(null, { status: 202 }) };
    }

    it("posts logo_overlay null when the picker stays off", async () => {
      const postMock = vi.fn<GenerateFormApiClient["POST"]>().mockResolvedValueOnce(created());
      renderWithLogoKit(postMock);

      fireEvent.click(screen.getByRole("button", { name: /generate/i }));
      await waitFor(() => expect(postMock).toHaveBeenCalledTimes(1));
      expect(postedBody(postMock).logo_overlay).toBeNull();
    });

    it("posts the chosen logo and corner when the picker is on", async () => {
      const postMock = vi.fn<GenerateFormApiClient["POST"]>().mockResolvedValueOnce(created());
      renderWithLogoKit(postMock);

      fireEvent.click(screen.getByRole("checkbox", { name: /add a logo/i }));
      fireEvent.click(screen.getByRole("radio", { name: /top left/i }));
      fireEvent.click(screen.getByRole("button", { name: /generate/i }));

      await waitFor(() => expect(postMock).toHaveBeenCalledTimes(1));
      expect(postedBody(postMock).logo_overlay).toEqual({ logo: "primary", position: "top_left" });
    });

    it("clears the overlay when output switches to caption only", async () => {
      const postMock = vi.fn<GenerateFormApiClient["POST"]>().mockResolvedValueOnce(created());
      renderWithLogoKit(postMock);

      fireEvent.click(screen.getByRole("checkbox", { name: /add a logo/i }));
      fireEvent.change(screen.getByLabelText(/^output$/i), { target: { value: "caption" } });
      expect(screen.queryByRole("checkbox", { name: /add a logo/i })).not.toBeInTheDocument();
      fireEvent.change(screen.getByLabelText(/^output$/i), {
        target: { value: "caption_and_image" },
      });
      expect(screen.getByRole("checkbox", { name: /add a logo/i })).not.toBeChecked();
      fireEvent.change(screen.getByLabelText(/^output$/i), { target: { value: "caption" } });
      fireEvent.click(screen.getByRole("button", { name: /generate/i }));

      await waitFor(() => expect(postMock).toHaveBeenCalledTimes(1));
      expect(postedBody(postMock).logo_overlay).toBeNull();
    });

    it("shows brand_kit.logo_missing once, next to the picker, with a link to the kit", async () => {
      const message =
        "This Brand Kit doesn't have the selected logo. Upload it or choose another logo.";
      const postMock = vi.fn<GenerateFormApiClient["POST"]>().mockResolvedValueOnce({
        error: {
          error: {
            code: "brand_kit.logo_missing",
            message,
            details: { logo: "primary" },
            request_id: "77777777-7777-7777-7777-777777777777",
          },
        },
        response: new Response(null, { status: 422 }),
      });
      renderWithLogoKit(postMock);

      fireEvent.click(screen.getByRole("checkbox", { name: /add a logo/i }));
      fireEvent.click(screen.getByRole("button", { name: /generate/i }));

      await waitFor(() => expect(screen.getAllByText(message, { exact: false })).toHaveLength(1));
      expect(screen.getByRole("link", { name: /manage logos/i })).toHaveAttribute(
        "href",
        `/brand-kits/${KIT_WITH_LOGO.id}`,
      );
      expect(screen.getByRole("checkbox", { name: /add a logo/i })).toBeChecked();
    });
  });

  it.each([
    {
      code: "rate_limited.per_minute",
      message: "You've started 10 generations in the last minute. Try again in 12 seconds.",
      retryAfterS: 12,
    },
    {
      code: "rate_limited.concurrent",
      message: "You already have 3 generations running. Try again when one finishes.",
      retryAfterS: 10,
    },
  ])(
    "handles 429 $code by disabling Generate for retry_after_s without auto-resubmitting",
    async ({ code, message, retryAfterS }) => {
      vi.useFakeTimers();
      const postMock = vi.fn<GenerateFormApiClient["POST"]>().mockResolvedValueOnce({
        error: {
          error: {
            code,
            message,
            details: { retry_after_s: retryAfterS },
            request_id: "55555555-5555-4555-8555-555555555555",
          },
        },
        response: new Response(null, { status: 429 }),
      });
      const onSubmitted = vi.fn();

      render(
        <GenerateForm
          brandKits={[KIT_1]}
          credentials={GEMINI_ONLY_VALID}
          models={MODELS}
          client={{ POST: postMock }}
          onSubmitted={onSubmitted}
        />,
      );

      fillValidForm();

      const submit = screen.getByRole("button", { name: /generate/i });
      await act(async () => {
        fireEvent.click(submit);
      });

      expect(screen.getByRole("alert")).toHaveTextContent(message);
      expect(submit).toBeDisabled();
      expect(postMock).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync((retryAfterS - 1) * 1000);
      });
      expect(submit).toBeDisabled();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
      expect(submit).toBeEnabled();
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
      expect(postMock).toHaveBeenCalledTimes(1);
      expect(onSubmitted).not.toHaveBeenCalled();
    },
  );
});

