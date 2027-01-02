import React from "react";
import type { BrandKitValues } from "./schema";

/** A family name is user text, so quotes and backslashes are escaped before it reaches CSS. */
export function fontStack(font: { family: string; fallback: string }): string {
  const family = font.family.trim().replace(/["\\]/g, "\\$&");
  return family ? `"${family}", ${font.fallback}` : font.fallback;
}

export function FontPreview({ fonts }: { fonts: BrandKitValues["fonts"] }) {
  return (
    <div role="group" aria-label="Font preview" className="rounded-lg bg-stage p-4">
      <p className="text-2xl leading-8" style={{ fontFamily: fontStack(fonts.heading) }}>
        Your heading looks like this
      </p>
      <p className="mt-1" style={{ fontFamily: fontStack(fonts.body) }}>
        Your body text looks like this.
      </p>
      <p className="mt-3 text-sm text-ink-soft">
        If a font isn&apos;t installed on this device, a similar one is shown.
      </p>
    </div>
  );
}
