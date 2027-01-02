// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const getMock = vi.fn();
const postMock = vi.fn();

vi.mock("@/lib/api", () => ({
  api: { GET: getMock, POST: postMock },
  redirectToSignIn: vi.fn(),
  refreshAccessToken: vi.fn(),
  withSuppressAuthRedirect: (fn: () => unknown) => fn(),
}));
vi.mock("@/features/shell/AppShell", () => ({ useNewPostKey: () => 0 }));
vi.mock("next/navigation", () => ({ useSearchParams: () => null }));

const { GenerateScreen } = await import("./GenerateScreen");

const KIT_ID = "11111111-1111-4111-8111-111111111111";
const model = (provider: string, kind: string) => ({
  id: `${provider}-${kind}`,
  display_name: `${provider} ${kind}`,
  provider,
  kind,
  aspect_ratios: [],
});

function generation(overrides: Record<string, unknown>) {
  return {
    id: "gen-1",
    status: "failed",
    stage: null,
    provider: "gemini",
    platform: "instagram",
    text_model: "gemini-text",
    image_model: null,
    content_id: null,
    error: { code: "provider.timeout", message: "Timed out.", details: {}, request_id: "r" },
    ...overrides,
  };
}

function renderScreen() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <GenerateScreen />
    </QueryClientProvider>,
  );
}

function choose(label: RegExp, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

describe("GenerateScreen", () => {
  afterEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it("shows the reference and retries when setup fails", async () => {
    getMock.mockResolvedValue({
      error: { error: { code: "internal.error", request_id: "req-7" } },
    });
    renderScreen();
    expect(await screen.findByText("Reference: req-7")).toBeTruthy();
    const calls = getMock.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(getMock.mock.calls.length).toBeGreaterThan(calls));
  });

  it("generates, and repeats the same brief with another provider after a failure", async () => {
    getMock.mockImplementation(async (path: string, init?: { params: { path: { generation_id: string } } }) => {
      switch (path) {
        case "/api/v1/brand-kits":
          return { data: { items: [{ id: KIT_ID, name: "Acme", logos: [] }], next_cursor: null } };
        case "/api/v1/credentials":
          return {
            data: {
              items: ["gemini", "openai"].map((provider) => ({ provider, status: "valid" })),
            },
          };
        case "/api/v1/models":
          return {
            data: {
              providers: {
                gemini: { text: [model("gemini", "text")], image: [] },
                openai: { text: [model("openai", "text")], image: [] },
              },
            },
          };
        default:
          return { data: generation({ id: init!.params.path.generation_id }) };
      }
    });
    postMock
      .mockResolvedValueOnce({ data: generation({ status: "queued", error: null }), response: new Response() })
      .mockResolvedValueOnce({ data: generation({ id: "gen-2" }), response: new Response() });

    renderScreen();
    expect((await screen.findByLabelText(/brand kit/i) as HTMLSelectElement).value).toBe("");
    choose(/^output$/i, "caption");
    choose(/brand kit/i, KIT_ID);
    choose(/platform/i, "instagram");
    choose(/^provider$/i, "gemini");
    choose(/text model/i, "gemini-text");
    choose(/brief/i, "Winter blend is back on Sunday.");
    fireEvent.click(screen.getByRole("button", { name: "Generate" }));

    fireEvent.click(await screen.findByRole("button", { name: "Try with OpenAI" }));
    fireEvent.click(screen.getByRole("button", { name: "Switch and generate" }));

    await waitFor(() => expect(postMock).toHaveBeenCalledTimes(2));
    expect(postMock.mock.calls[1]![1].body).toMatchObject({
      brief: "Winter blend is back on Sunday.",
      brand_kit_id: KIT_ID,
      provider: "openai",
      text_model: "openai-text",
      image_model: null,
    });
    const keys = postMock.mock.calls.map(
      ([, init]) => init.params?.header?.["Idempotency-Key"] ?? init.headers["Idempotency-Key"],
    );
    expect(new Set(keys).size).toBe(2);
  });
});
