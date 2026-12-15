import { describe, expect, it } from "vitest";
import { formatForCopy } from "./formatForCopy";

describe("formatForCopy", () => {
  it("formats caption and hashtags for each platform, normalizing # and dropping duplicates", () => {
    for (const platform of ["facebook", "instagram", "linkedin"] as const) {
      expect(formatForCopy("Hello world", ["launch", "#Sale", "##sale", "  ", "#Launch"], platform)).toBe(
        "Hello world\n\n#launch #Sale",
      );
    }
  });

  it("returns caption only when there are no hashtags", () => {
    expect(formatForCopy("Just a caption", [], "instagram")).toBe("Just a caption");
    expect(formatForCopy("Just a caption", ["  ", "#"], "facebook")).toBe("Just a caption");
  });

  it("leaves Arabic captions untouched", () => {
    expect(
      formatForCopy("عرض خاص للقهوة المختصة اليوم!", ["قهوة", "#عرض"], "instagram"),
    ).toBe("عرض خاص للقهوة المختصة اليوم!\n\n#قهوة #عرض");
  });
});
