// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

import { LogoOverlayPicker } from "./LogoOverlayPicker";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type LogoOut = components["schemas"]["LogoOut"];
type LogoOverlay = components["schemas"]["LogoOverlay"];

function logo(kind: LogoOut["kind"]): LogoOut {
  return {
    kind,
    url: `https://example.test/${kind}.png`,
    expires_at: "2026-12-14T11:00:00Z",
    mime_type: "image/png",
    width: 200,
    height: 200,
  } as LogoOut;
}

function kit(logos: LogoOut[]): BrandKitOut {
  return {
    id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    name: "Roastery Brand",
    colors: [{ hex: "#112233", role: "primary", label: null }],
    fonts: {
      heading: { family: "Inter", fallback: "sans-serif" },
      body: { family: "Inter", fallback: "sans-serif" },
    },
    logos,
    created_at: "2026-12-14T10:00:00Z",
    updated_at: "2026-12-14T10:00:00Z",
  };
}

function Harness({
  brandKit,
  output = "caption_and_image",
  initial = null,
  onChange,
  error = null,
}: {
  brandKit: BrandKitOut;
  output?: "caption" | "caption_and_image";
  initial?: LogoOverlay | null;
  onChange: (value: LogoOverlay | null) => void;
  error?: { code: string; message: string } | null;
}) {
  const [value, setValue] = React.useState<LogoOverlay | null>(initial);
  return (
    <LogoOverlayPicker
      brandKit={brandKit}
      output={output}
      value={value}
      onChange={(next) => {
        setValue(next);
        onChange(next);
      }}
      error={error}
    />
  );
}

describe("LogoOverlayPicker", () => {
  afterEach(() => {
    cleanup();
  });

  it("is off by default: the switch is unchecked and no logo controls show", () => {
    const onChange = vi.fn();
    render(<Harness brandKit={kit([logo("primary")])} onChange={onChange} />);

    expect(screen.getByRole("checkbox", { name: /add a logo/i })).not.toBeChecked();
    expect(screen.queryByRole("combobox", { name: /logo/i })).not.toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("offers only the kit's logos and all four corners, and emits {logo, position}", () => {
    const onChange = vi.fn();
    render(<Harness brandKit={kit([logo("primary"), logo("icon")])} onChange={onChange} />);

    fireEvent.click(screen.getByRole("checkbox", { name: /add a logo/i }));
    expect(onChange).toHaveBeenLastCalledWith({ logo: "primary", position: "bottom_right" });

    const select = screen.getByRole("combobox", { name: /^logo$/i });
    const options = Array.from(select.querySelectorAll("option")).map((o) => o.value);
    expect(options).toEqual(["primary", "icon"]);

    const corners = screen.getAllByRole("radio").map((r) => (r as HTMLInputElement).value);
    expect(corners).toEqual(["top_left", "top_right", "bottom_left", "bottom_right"]);
    expect(screen.getByRole("radio", { name: /bottom right/i })).toBeChecked();

    fireEvent.change(select, { target: { value: "icon" } });
    expect(onChange).toHaveBeenLastCalledWith({ logo: "icon", position: "bottom_right" });

    fireEvent.click(screen.getByRole("radio", { name: /top left/i }));
    expect(onChange).toHaveBeenLastCalledWith({ logo: "icon", position: "top_left" });

    fireEvent.click(screen.getByRole("checkbox", { name: /add a logo/i }));
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it("renders nothing for caption-only output", () => {
    const { container } = render(
      <Harness brandKit={kit([logo("primary")])} output="caption" onChange={vi.fn()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("shows brand_kit.logo_missing with a link to the kit's logo settings", () => {
    render(
      <Harness
        brandKit={kit([logo("primary")])}
        initial={{ logo: "primary", position: "bottom_right" }}
        onChange={vi.fn()}
        error={{
          code: "brand_kit.logo_missing",
          message:
            "This Brand Kit doesn't have the selected logo. Upload it or choose another logo.",
        }}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This Brand Kit doesn't have the selected logo. Upload it or choose another logo.",
    );
    expect(screen.getByRole("link", { name: /manage logos/i })).toHaveAttribute(
      "href",
      "/brand-kits/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    );
  });

  it("disables the switch with a note and a link when the kit has no logos", () => {
    render(<Harness brandKit={kit([])} onChange={vi.fn()} />);

    expect(screen.getByRole("checkbox", { name: /add a logo/i })).toBeDisabled();
    expect(screen.getByText(/this brand kit has no logos yet/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /add a logo to this kit/i })).toHaveAttribute(
      "href",
      "/brand-kits/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    );
  });

  it("groups the corners under a labelled fieldset so they're keyboard operable", () => {
    render(
      <Harness
        brandKit={kit([logo("light")])}
        initial={{ logo: "light", position: "top_right" }}
        onChange={vi.fn()}
      />,
    );

    const group = screen.getByRole("group", { name: /corner/i });
    const radios = screen.getAllByRole("radio");
    for (const radio of radios) {
      expect(group).toContainElement(radio);
    }
    // Native radios share one name, so arrow keys move between them.
    expect(new Set(radios.map((r) => (r as HTMLInputElement).name)).size).toBe(1);
    expect(screen.getByRole("radio", { name: /top right/i })).toBeChecked();
  });
});
