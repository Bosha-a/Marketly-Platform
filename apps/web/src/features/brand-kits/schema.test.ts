import { describe, expect, it } from "vitest";
import { brandKitSchema } from "./schema";

const color = (overrides = {}) => ({ hex: "#7C3AED", label: "", role: "primary", ...overrides });
const font = { family: "Noto Sans", fallback: "sans-serif" };
const kit = (overrides = {}) => ({
  name: "Acme",
  colors: [color()],
  fonts: { heading: font, body: font },
  ...overrides,
});
const others = (count: number) => Array.from({ length: count }, () => color({ role: "neutral" }));

describe("brandKitSchema", () => {
  it.each([
    ["one color", kit()],
    ["a 60-character name with spaces around it", kit({ name: ` ${"a".repeat(60)} ` })],
    ["ten colors", kit({ colors: [color(), ...others(9)] })],
    ["a 40-character label", kit({ colors: [color({ label: "a".repeat(40) })] })],
    ["a lowercase code", kit({ colors: [color({ hex: "#a1b2c3" })] })],
  ])("accepts %s", (_name, value) => {
    expect(brandKitSchema.safeParse(value).success).toBe(true);
  });

  it.each([
    ["an empty name", kit({ name: "  " }), "name"],
    ["a 61-character name", kit({ name: "a".repeat(61) }), "name"],
    ["no colors", kit({ colors: [] }), "colors"],
    ["eleven colors", kit({ colors: [color(), ...others(10)] }), "colors"],
    ["no primary color", kit({ colors: others(2) }), "colors"],
    ["two primary colors", kit({ colors: [color(), color()] }), "colors"],
    ["a bad code", kit({ colors: [color({ hex: "#12345G" })] }), "colors.0.hex"],
    ["a 41-character label", kit({ colors: [color({ label: "a".repeat(41) })] }), "colors.0.label"],
    ["an unknown role", kit({ colors: [color(), color({ role: "main" })] }), "colors.1.role"],
    [
      "an empty font name",
      kit({ fonts: { heading: { ...font, family: " " }, body: font } }),
      "fonts.heading.family",
    ],
    [
      "a 61-character font name",
      kit({ fonts: { heading: font, body: { ...font, family: "a".repeat(61) } } }),
      "fonts.body.family",
    ],
  ])("refuses %s and names the field", (_name, value, path) => {
    const result = brandKitSchema.safeParse(value);
    expect(result.error?.issues.map((issue) => issue.path.join("."))).toContain(path);
  });
});
