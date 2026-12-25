// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it } from "vitest";
import type { components } from "@marketly/api-client";

import { VersionList } from "./VersionList";

type ContentVersion = components["schemas"]["ContentVersion"];

const VERSIONS: ContentVersion[] = [
  { id: "v1", created_at: "2026-12-20T10:00:00Z", source_content_id: null },
  { id: "v2", created_at: "2026-12-20T10:05:00Z", source_content_id: "v1" },
  { id: "v3", created_at: "2026-12-20T10:10:00Z", source_content_id: "v2" },
];

describe("VersionList", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders nothing extra for a single version (empty state)", () => {
    const { container } = render(
      <VersionList versions={[VERSIONS[0]!]} currentId="v1" />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("lists versions in order with labels, aria-current on current, and links to others", () => {
    render(<VersionList versions={VERSIONS} currentId="v2" />);

    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent(/version 1/i);
    expect(items[1]).toHaveTextContent(/version 2/i);
    expect(items[2]).toHaveTextContent(/version 3/i);

    const v1Link = screen.getByRole("link", { name: /version 1/i });
    expect(v1Link).toHaveAttribute("href", "/library/v1");
    const v3Link = screen.getByRole("link", { name: /version 3/i });
    expect(v3Link).toHaveAttribute("href", "/library/v3");

    const current = screen.getByText(/^version 2$/i);
    expect(current).toHaveAttribute("aria-current", "true");
    expect(screen.queryByRole("link", { name: /version 2/i })).not.toBeInTheDocument();
  });
});
