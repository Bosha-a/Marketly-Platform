// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React, { type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = { GET: vi.fn(), PUT: vi.fn(), POST: vi.fn(), PATCH: vi.fn(), DELETE: vi.fn() };
const push = vi.fn();
vi.mock("@/lib/api", () => ({ api }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const { BrandKitEditor, NewBrandKitScreen } = await import("./BrandKitEditor");
const { BrandKitsScreen } = await import("./BrandKitsScreen");
const { BrandKitSelect } = await import("./BrandKitSelect");
const { fontStack } = await import("./FontPreview");
const { LogoSlot } = await import("./LogoSlot");
const { ApiRequestError } = await import("@/lib/errors");

const font = { family: "Georgia", fallback: "serif" };
const logo = {
  kind: "primary" as const,
  url: "https://files.test/logo.png",
  mime_type: "image/png",
  width: 100,
  height: 50,
  expires_at: "2030-01-01T00:00:00Z",
};
const kit = (overrides = {}) => ({
  id: "kit-1",
  name: "Acme",
  colors: [{ hex: "#7C3AED", label: null, role: "primary" }],
  fonts: { heading: font, body: font },
  logos: [],
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...overrides,
});
const failure = (code: string, status: number, details = {}) => ({
  error: { error: { code, message: "raw", details, request_id: "req-9" } },
  response: new Response(null, { status }),
});
const kits = (...items: object[]) =>
  api.GET.mockResolvedValue({ data: { items, next_cursor: null } });

function show(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}>{children}</QueryClientProvider>);
}
const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => vi.resetAllMocks());
afterEach(cleanup);

describe("BrandKitsScreen", () => {
  it("invites a new user to create a first kit", async () => {
    kits();
    show(<BrandKitsScreen />);
    expect(screen.getByRole("status", { name: "Loading Brand Kits" })).toBeTruthy();
    const link = await screen.findByRole("link", { name: "Create your first Brand Kit" });
    expect(link.getAttribute("href")).toBe("/brand-kits/new");
  });

  it("lists kits from every page with their color codes", async () => {
    api.GET.mockResolvedValueOnce({ data: { items: [kit()], next_cursor: "c2" } });
    api.GET.mockResolvedValueOnce({
      data: { items: [kit({ id: "kit-2", name: "Nile" })], next_cursor: null },
    });
    show(<BrandKitsScreen />);
    expect(await screen.findByRole("heading", { name: "Nile" })).toBeTruthy();
    expect(screen.getAllByText("#7C3AED")).toHaveLength(2);
    expect(api.GET.mock.calls[1]![1].params.query.cursor).toBe("c2");
  });

  it("shows a load error with its reference and a retry", async () => {
    api.GET.mockResolvedValue(failure("internal.error", 500));
    show(<BrandKitsScreen />);
    expect(await screen.findByText("Reference: req-9")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  it("stops offering a new kit at the limit of 20", async () => {
    kits(...Array.from({ length: 20 }, (_, n) => kit({ id: `k${n}`, name: `Kit ${n}` })));
    show(<BrandKitsScreen />);
    expect(await screen.findByText(/20 Brand Kits, the most you can keep/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: /Create/ })).toBeNull();
  });

  it("deletes only after a confirmation that names the kit", async () => {
    kits(kit());
    show(<BrandKitsScreen />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Acme" }));
    const dialog = within(screen.getByRole("dialog", { name: "Delete “Acme”?" }));
    expect(api.DELETE).not.toHaveBeenCalled();
    api.DELETE.mockResolvedValue({ response: new Response(null, { status: 204 }) });
    kits();
    fireEvent.click(dialog.getByRole("button", { name: "Delete Brand Kit" }));
    expect(await screen.findByText("Create your first Brand Kit")).toBeTruthy();
    expect(api.DELETE).toHaveBeenCalledTimes(1);
  });
});

describe("NewBrandKitScreen", () => {
  function fill() {
    type("Name", "Acme");
    type("Heading font", "Georgia");
    type("Body font", "Arial");
  }

  it("names each missing field and sends nothing", async () => {
    show(<NewBrandKitScreen />);
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText("Enter a name for this Brand Kit.")).toBeTruthy();
    expect(screen.getAllByText("Enter a font name.")).toHaveLength(2);
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("updates the swatch and the font preview as the user types", () => {
    show(<NewBrandKitScreen />);
    type("Code", "#12ABEF");
    expect((screen.getByLabelText("Pick color 1") as HTMLInputElement).value).toBe("#12abef");
    fireEvent.change(screen.getByLabelText("Pick color 1"), { target: { value: "#00ff00" } });
    expect((screen.getByLabelText("Code") as HTMLInputElement).value).toBe("#00FF00");
    type("Heading font", "Georgia");
    type("Heading style", "serif");
    expect(screen.getByText("Your heading looks like this").style.fontFamily).toMatch(
      /^"?Georgia"?, serif$/,
    );
  });

  it("refuses two primary colors", async () => {
    show(<NewBrandKitScreen />);
    fill();
    fireEvent.click(screen.getByRole("button", { name: "Add a color" }));
    const second = within(screen.getByRole("group", { name: "Color 2" }));
    fireEvent.change(second.getByLabelText("Role"), { target: { value: "primary" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText("Choose exactly one primary color.")).toBeTruthy();
    expect(api.POST).not.toHaveBeenCalled();
  });

  it("creates the kit and opens it to add logos", async () => {
    api.POST.mockResolvedValue({ data: kit() });
    show(<NewBrandKitScreen />);
    fill();
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/brand-kits/kit-1?created=1"));
    expect(api.POST.mock.calls[0]![1].body).toEqual({
      name: "Acme",
      colors: [{ hex: "#7C3AED", label: null, role: "primary" }],
      fonts: {
        heading: { family: "Georgia", fallback: "sans-serif" },
        body: { family: "Arial", fallback: "sans-serif" },
      },
    });
  });

  it.each([
    ["brand_kit.name_taken", 409, {}, "You already have a Brand Kit with this name."],
    ["brand_kit.limit_reached", 409, {}, "You've reached the Brand Kit limit. Delete one to add another."],
    ["validation.failed", 422, { fields: { "colors.0.hex": "Bad code." } }, "Bad code."],
    ["internal.error", 500, {}, "Reference: req-9"],
  ])("shows %s from the server", async (code, status, details, text) => {
    api.POST.mockResolvedValue(failure(code, status, details));
    show(<NewBrandKitScreen />);
    fill();
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText(text)).toBeTruthy();
    expect(push).not.toHaveBeenCalled();
  });
});

describe("BrandKitEditor", () => {
  it("saves changes and says so", async () => {
    kits(kit());
    api.PATCH.mockResolvedValue({ data: kit({ name: "Acme 2" }) });
    show(<BrandKitEditor kitId="kit-1" justCreated={false} />);
    await screen.findByRole("heading", { name: "Acme" });
    type("Name", "Acme 2");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Changes saved.")).toBeTruthy();
    expect(api.PATCH.mock.calls[0]![1].body.name).toBe("Acme 2");
  });

  it("says when the kit doesn't exist", async () => {
    kits(kit());
    show(<BrandKitEditor kitId="other" justCreated={false} />);
    expect(await screen.findByText(/could not be found/)).toBeTruthy();
  });

  it("uploads a logo as one file part", async () => {
    kits(kit());
    api.PUT.mockResolvedValue({ data: logo });
    show(<BrandKitEditor kitId="kit-1" justCreated />);
    const input = await screen.findByLabelText("Choose a file for Primary logo");
    const file = new File(["x"], "logo.png", { type: "image/png" });
    fireEvent.change(input, { target: { files: [file] } });
    await waitFor(() => expect(api.PUT).toHaveBeenCalledTimes(1));
    const init = api.PUT.mock.calls[0]![1];
    expect(init.params.path).toEqual({ brand_kit_id: "kit-1", logo_kind: "primary" });
    const body = init.bodySerializer ? init.bodySerializer(init.body) : init.body;
    expect([...(body as FormData).keys()]).toEqual(["file"]);
  });
});

describe("LogoSlot", () => {
  const props = { kind: "primary" as const, kitName: "Acme", onRemove: vi.fn() };
  const pick = () =>
    fireEvent.change(screen.getByLabelText("Choose a file for Primary logo"), {
      target: { files: [new File(["x"], "a.png")] },
    });

  it("previews the logo on a light and a dark tile", () => {
    render(<LogoSlot {...props} logo={logo} onUpload={vi.fn()} />);
    expect(screen.getByAltText("Primary logo on a light background")).toBeTruthy();
    expect(screen.getByAltText("Primary logo on a dark background")).toBeTruthy();
  });

  it.each([
    ["asset.too_large", 413, /too large/],
    ["request.too_large", 413, /too large/],
    ["asset.unsupported_type", 415, /isn't supported/],
  ])("explains %s", async (code, status, text) => {
    const onUpload = vi.fn().mockRejectedValue(new ApiRequestError({ code, status }));
    render(<LogoSlot {...props} logo={undefined} onUpload={onUpload} />);
    pick();
    expect((await screen.findByRole("alert")).textContent).toMatch(text);
  });

  it("removes only after confirming", async () => {
    const onRemove = vi.fn().mockResolvedValue(undefined);
    render(<LogoSlot {...props} onRemove={onRemove} logo={logo} onUpload={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Remove Primary logo" }));
    expect(onRemove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove logo" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(onRemove).toHaveBeenCalledTimes(1);
  });

  it("asks for a new link once when the image fails to load", () => {
    const onLinkExpired = vi.fn();
    render(
      <LogoSlot {...props} logo={logo} onUpload={vi.fn()} onLinkExpired={onLinkExpired} />,
    );
    const image = screen.getByAltText("Primary logo on a light background");
    fireEvent.error(image);
    fireEvent.error(image);
    expect(onLinkExpired).toHaveBeenCalledTimes(1);
  });
});

describe("BrandKitSelect", () => {
  it("starts empty even with one kit, and is required", () => {
    render(<BrandKitSelect id="k" kits={[kit()]} value="" onChange={vi.fn()} />);
    const select = screen.getByLabelText("Brand Kit") as HTMLSelectElement;
    expect(select.value).toBe("");
    expect(select.selectedOptions[0]!.textContent).toBe("Choose a Brand Kit");
    expect(select.checkValidity()).toBe(false);
  });
});

describe("fontStack", () => {
  it("keeps quotes in a font name from ending the CSS string", () => {
    expect(fontStack({ family: 'A"; color: red', fallback: "serif" })).toBe(
      '"A\\"; color: red", serif',
    );
    expect(fontStack({ family: " ", fallback: "serif" })).toBe("serif");
  });
});
