import { describe, expect, it } from "vitest";

import { formatLocalDate, previewOf } from "./display";

describe("previewOf", () => {
  it("cuts at code points, never inside a surrogate pair", () => {
    const preview = previewOf("🔥".repeat(145));
    expect(Array.from(preview)).toHaveLength(140);
    expect(preview).toBe("🔥".repeat(140));
  });

  it("returns short text unchanged", () => {
    expect(previewOf("عرض اليوم")).toBe("عرض اليوم");
  });
});

describe("formatLocalDate", () => {
  it("formats in the viewer's time zone and leaves bad input alone", () => {
    const iso = "2026-12-15T23:30:00Z";
    expect(formatLocalDate(iso)).toBe(
      new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(iso)),
    );
    expect(formatLocalDate("not a date")).toBe("not a date");
  });
});
