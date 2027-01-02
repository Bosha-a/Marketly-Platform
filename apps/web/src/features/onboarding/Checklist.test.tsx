// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = { GET: vi.fn() };
vi.mock("@/lib/api", () => ({ api }));
vi.mock("next/navigation", () => ({ useSearchParams: () => null }));
const { Checklist } = await import("./Checklist");

function show(status: string | null, kits: number, posts: number) {
  api.GET.mockImplementation(async (path: string) => {
    if (path === "/api/v1/credentials") return { data: { items: [{ provider: "openai", status }] } };
    const count = path === "/api/v1/brand-kits" ? kits : posts;
    return { data: { items: Array.from({ length: count }, (_, id) => ({ id })), next_cursor: null } };
  });
  return mount();
}
function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Checklist />
    </QueryClientProvider>,
  );
}

describe("Checklist", () => {
  beforeEach(() => vi.resetAllMocks());
  afterEach(cleanup);

  it("links a new user to all three steps", async () => {
    show(null, 0, 0);
    await screen.findByText("Three steps to your first post");
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
      "/settings/api-keys",
      "/brand-kits/new",
      "/generate",
    ]);
  });

  it("counts only a valid key, and marks finished steps", async () => {
    show("invalid", 1, 0);
    expect(await screen.findByRole("link", { name: "Add an API key" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Create a Brand Kit" })).toBeNull();
    expect(screen.getAllByText("Done")).toHaveLength(1);
  });

  it("disappears when every step is done", async () => {
    const { container } = show("valid", 1, 1);
    await waitFor(() => expect(api.GET).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(container.innerHTML).toBe(""));
  });

  it("shows a failed check with its reference and retries it", async () => {
    api.GET.mockResolvedValue({ error: { error: { code: "internal.error", request_id: "req-3" } } });
    mount();
    expect(await screen.findByText("Reference: req-3")).toBeTruthy();
    show("valid", 1, 1);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByText("Reference: req-3")).toBeNull());
  });
});
