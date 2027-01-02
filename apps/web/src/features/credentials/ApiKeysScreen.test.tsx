// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = { GET: vi.fn(), PUT: vi.fn(), POST: vi.fn(), DELETE: vi.fn() };
vi.mock("@/lib/api", () => ({ api }));

const { ApiKeysScreen } = await import("./ApiKeysScreen");

// Assembled at runtime so the secret scan never sees a key-shaped literal.
const KEY = "sk-" + "A1b2".repeat(6) + "a9F2";

const missing = (provider: string) => ({
  provider,
  configured: false,
  status: null,
  key_hint: null,
  last_error_code: null,
  last_verified_at: null,
});
const saved = (provider: string, overrides: Record<string, unknown> = {}) => ({
  ...missing(provider),
  configured: true,
  status: "valid",
  key_hint: "…a9F2",
  last_verified_at: new Date(Date.now() - 125_000).toISOString(),
  ...overrides,
});
const failure = (code: string, status: number, details = {}) => ({
  error: { error: { code, message: "raw", details, request_id: "req-9" } },
  response: new Response(null, { status }),
});

let client: QueryClient;

function show(openai: object, gemini: object = missing("gemini")) {
  api.GET.mockResolvedValue({ data: { items: [openai, gemini] } });
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ApiKeysScreen />
    </QueryClientProvider>,
  );
}
const card = () => screen.findByRole("region", { name: "OpenAI" });

async function typeKey(buttonName: RegExp) {
  const region = within(await card());
  fireEvent.click(region.getByRole("button", { name: buttonName }));
  const input = region.getByLabelText("Paste your OpenAI API key") as HTMLInputElement;
  fireEvent.change(input, { target: { value: `  ${KEY} ` } });
  fireEvent.click(region.getByRole("button", { name: "Save key" }));
  return { region, input };
}

describe("ApiKeysScreen", () => {
  beforeEach(() => vi.resetAllMocks());
  afterEach(cleanup);

  it("shows placeholders, then Gemini and OpenAI in that order", async () => {
    show(missing("openai"));
    expect(screen.getByRole("status", { name: "Loading API keys" })).toBeTruthy();
    await card();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Google Gemini",
      "OpenAI",
    ]);
    expect(screen.getAllByText("Not added")).toHaveLength(2);
  });

  it("shows a load error with its reference, and retries", async () => {
    show(missing("openai"));
    cleanup();
    api.GET.mockResolvedValue(failure("internal.error", 500));
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <ApiKeysScreen />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Reference: req-9")).toBeTruthy();
    const calls = api.GET.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(api.GET.mock.calls.length).toBeGreaterThan(calls));
  });

  it("shows a valid key's hint and when it was checked", async () => {
    show(saved("openai"));
    const region = within(await card());
    expect(region.getByText("Valid")).toBeTruthy();
    expect(region.getByText("Key ending …a9F2")).toBeTruthy();
    expect(region.getByText("Checked 2 minutes ago")).toBeTruthy();
  });

  it("explains a rejected key and an account with no quota", async () => {
    show(saved("openai", { status: "invalid", last_error_code: "provider.invalid_credentials" }));
    expect(within(await card()).getByText("This key was rejected by OpenAI.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Re-enter OpenAI key" })).toBeTruthy();
    cleanup();
    show(saved("openai", { last_error_code: "provider.quota_exceeded" }));
    expect(
      within(await card()).getByText("This key works, but your OpenAI account is out of quota."),
    ).toBeTruthy();
  });

  it("saves the trimmed key, blocks a second click, then reloads the statuses", async () => {
    show(missing("openai"));
    let finish: (value: unknown) => void = () => undefined;
    api.PUT.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    const { region } = await typeKey(/Add key for OpenAI/);
    const button = region.getByRole("button", { name: "Checking your key…" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(api.PUT).toHaveBeenCalledWith("/api/v1/credentials/{provider}", {
      params: { path: { provider: "openai" } },
      body: { api_key: KEY },
    });
    api.GET.mockResolvedValue({ data: { items: [saved("openai")] } });
    finish({ data: saved("openai") });
    expect(await region.findByText("Valid")).toBeTruthy();
    expect(region.queryByLabelText("Paste your OpenAI API key")).toBeNull();
  });

  it("names the expected prefix for a badly formatted key", async () => {
    show(missing("openai"));
    api.PUT.mockResolvedValue(failure("credentials.bad_format", 422));
    const { region, input } = await typeKey(/Add key for OpenAI/);
    expect(await region.findByText(/it should start with sk-/)).toBeTruthy();
    expect(input.getAttribute("aria-invalid")).toBe("true");
  });

  it("asks for a key when the field is empty and sends nothing", async () => {
    show(missing("openai"));
    const region = within(await card());
    fireEvent.click(region.getByRole("button", { name: "Add key for OpenAI" }));
    fireEvent.click(region.getByRole("button", { name: "Save key" }));
    expect(region.getByText("Paste your OpenAI API key.")).toBeTruthy();
    expect(api.PUT).not.toHaveBeenCalled();
  });

  it("says the key was saved when the provider can't be reached", async () => {
    show(missing("openai"));
    api.PUT.mockImplementation(async () => {
      api.GET.mockResolvedValue({
        data: { items: [saved("openai", { status: "unverified", last_verified_at: null })] },
      });
      return failure("provider.timeout", 502, { key_saved: true });
    });
    const { region } = await typeKey(/Add key for OpenAI/);
    expect((await region.findByRole("alert")).textContent).toBe(
      "Your key was saved, but we couldn't reach OpenAI. Try again.",
    );
    expect(region.getByText("Not verified")).toBeTruthy();
    expect(region.getByRole("button", { name: "Re-check OpenAI key" })).toBeTruthy();
  });

  it("re-checks a key and shows that it is working", async () => {
    show(saved("openai"));
    api.POST.mockReturnValue(new Promise(() => undefined));
    const region = within(await card());
    fireEvent.click(region.getByRole("button", { name: "Re-check OpenAI key" }));
    expect(await region.findByText("Checking your key…")).toBeTruthy();
    expect(api.POST).toHaveBeenCalledWith("/api/v1/credentials/{provider}/verify", {
      params: { path: { provider: "openai" } },
    });
  });

  it("removes a key only after confirming", async () => {
    show(saved("openai"));
    const region = within(await card());
    fireEvent.click(region.getByRole("button", { name: "Remove OpenAI key" }));
    let dialog = within(screen.getByRole("dialog", { name: "Remove your OpenAI key?" }));
    expect(
      dialog.getByText(
        "Generations with OpenAI will stop working until you add a new key.",
      ),
    ).toBeTruthy();
    fireEvent.click(dialog.getByRole("button", { name: "Cancel" }));
    expect(api.DELETE).not.toHaveBeenCalled();

    fireEvent.click(region.getByRole("button", { name: "Remove OpenAI key" }));
    dialog = within(screen.getByRole("dialog"));
    api.DELETE.mockResolvedValue({ response: new Response(null, { status: 204 }) });
    api.GET.mockResolvedValue({ data: { items: [missing("openai")] } });
    fireEvent.click(dialog.getByRole("button", { name: "Remove key" }));
    expect(await region.findByText("Not added")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("API key leaks (KEY-R6)", () => {
  beforeEach(() => vi.resetAllMocks());
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it.each([
    ["success", { data: saved("openai") }],
    ["a bad format", failure("credentials.bad_format", 422)],
    ["a server error", failure("internal.error", 500)],
  ])("keeps no copy of the key after %s", async (_name, reply) => {
    const logs = (["log", "info", "warn", "error", "debug"] as const).map((method) =>
      vi.spyOn(console, method).mockImplementation(() => undefined),
    );
    show(missing("openai"));
    api.PUT.mockResolvedValue(reply);
    const { input } = await typeKey(/Add key for OpenAI/);
    expect(input.type).toBe("password");
    for (const [name, value] of [
      ["name", "api_key"],
      ["autocomplete", "off"],
      ["autocorrect", "off"],
      ["autocapitalize", "none"],
      ["spellcheck", "false"],
      ["data-1p-ignore", "true"],
      ["data-lpignore", "true"],
      ["data-bwignore", "true"],
    ] as const) {
      expect(input.getAttribute(name)).toBe(value);
    }

    await waitFor(() => expect(input.value).toBe(""));
    const cached = JSON.stringify([
      client.getQueryCache().getAll().map((query) => query.state),
      client.getMutationCache().getAll().map((mutation) => mutation.state),
    ]);
    for (const place of [
      document.body.innerHTML,
      cached,
      JSON.stringify({ ...localStorage }),
      JSON.stringify({ ...sessionStorage }),
      window.location.href,
      JSON.stringify(logs.map((log) => log.mock.calls.map((call) => call.map(String)))),
    ]) {
      expect(place).not.toContain(KEY);
    }
  });
});
