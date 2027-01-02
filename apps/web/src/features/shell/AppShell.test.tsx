// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const getMock = vi.fn();
let pathname = "/library/post-1";

vi.mock("@/lib/api", () => ({ api: { GET: getMock } }));
vi.mock("@/app/(auth)/actions", () => ({ signOut: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => pathname,
  useSearchParams: () => null,
}));

const { AppShell, useNewPostKey } = await import("./AppShell");

function NewPostProbe() {
  return <p>draft {useNewPostKey()}</p>;
}

function renderShell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AppShell email="user@example.com" theme="light">
        <NewPostProbe />
      </AppShell>
    </QueryClientProvider>,
  );
  return client;
}

describe("AppShell", () => {
  beforeEach(() => {
    pathname = "/library/post-1";
    getMock.mockResolvedValue({
      data: {
        items: [{ id: "post-1", platform: "instagram", caption_preview: "خلطة الشتاء" }],
        next_cursor: null,
      },
    });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    delete document.documentElement.dataset.theme;
  });

  it("puts the skip link first and marks the current section", () => {
    renderShell();
    expect(screen.getAllByRole("link")[0]!.textContent).toBe("Skip to content");
    const nav = within(screen.getByRole("navigation", { name: "Main" }));
    expect(nav.getByRole("link", { name: "Library" }).getAttribute("aria-current")).toBe("true");
    expect(nav.getByRole("link", { name: "Generate" }).getAttribute("aria-current")).toBeNull();
  });

  it("links the logo to Generate", () => {
    renderShell();
    const logo = screen.getByRole("link", { name: "Marketly, go to Generate" });
    expect(logo.getAttribute("href")).toBe("/generate");
  });

  it("starts an empty form each time New post is pressed", () => {
    renderShell();
    const link = screen.getByRole("link", { name: "New post" });
    link.addEventListener("click", (event) => event.preventDefault());
    fireEvent.click(link);
    expect(screen.getByText("draft 1")).toBeTruthy();
  });

  it("lists recent posts and marks the open one", async () => {
    renderShell();
    const link = await screen.findByRole("link", { name: /Instagram post: خلطة الشتاء/ });
    expect(link.getAttribute("href")).toBe("/library/post-1");
    expect(link.getAttribute("aria-current")).toBe("page");
  });

  it("offers Retry when recent posts fail", async () => {
    getMock.mockResolvedValue({ error: { error: { code: "internal.error" } } });
    renderShell();
    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
    await waitFor(() => expect(getMock).toHaveBeenCalledTimes(2));
  });

  it("opens the profile list with Settings, and closes it on Escape", () => {
    renderShell();
    const button = screen.getByRole("button", { name: "Profile" });
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByText("user@example.com")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Settings" }).getAttribute("href")).toBe(
      "/settings/api-keys",
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    expect(document.activeElement).toBe(button);
  });

  it("clears cached data on sign-out", async () => {
    const client = renderShell();
    await screen.findByRole("link", { name: /Instagram post/ });
    fireEvent.click(screen.getByRole("button", { name: "Profile" }));
    const clear = vi.spyOn(client, "clear");
    fireEvent.submit(screen.getByRole("button", { name: "Sign out" }).closest("form")!);
    expect(clear).toHaveBeenCalledTimes(1);
  });

  it("switches the theme and remembers it", () => {
    renderShell();
    const toggle = screen.getByRole("button", { name: "Dark mode" });
    expect(toggle.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.cookie).toContain("theme=dark");
  });
});
