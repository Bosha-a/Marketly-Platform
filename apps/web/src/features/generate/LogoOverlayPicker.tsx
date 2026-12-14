"use client";

import React, { useId } from "react";
import type { components } from "@marketly/api-client";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type LogoKind = components["schemas"]["LogoKind"];
type LogoOverlay = components["schemas"]["LogoOverlay"];
type Corner = LogoOverlay["position"];

export const LOGO_MISSING_CODE = "brand_kit.logo_missing";

const LOGO_LABELS: Record<LogoKind, string> = {
  primary: "Primary",
  light: "Light",
  icon: "Icon",
};

const CORNERS: { value: Corner; label: string }[] = [
  { value: "top_left", label: "Top left" },
  { value: "top_right", label: "Top right" },
  { value: "bottom_left", label: "Bottom left" },
  { value: "bottom_right", label: "Bottom right" },
];

const DEFAULT_CORNER: Corner = "bottom_right";

export interface LogoOverlayPickerProps {
  brandKit: BrandKitOut | null;
  output: "caption" | "caption_and_image";
  /** `null` means no overlay (the default, FR-003). */
  value: LogoOverlay | null;
  onChange: (value: LogoOverlay | null) => void;
  /** A submit or job error; `brand_kit.logo_missing` is shown next to the picker. */
  error?: { code: string; message: string } | null;
}

/**
 * Lets the user place one of the Brand Kit's logos in a corner of the image (feature 011).
 * Only the kit's own logos are offered, and nothing renders for caption-only output.
 */
export function LogoOverlayPicker({
  brandKit,
  output,
  value,
  onChange,
  error = null,
}: LogoOverlayPickerProps) {
  const idPrefix = useId();
  if (output !== "caption_and_image" || !brandKit) {
    return null;
  }

  const kinds = brandKit.logos.map((logo) => logo.kind);
  const hasLogos = kinds.length > 0;
  const enabled = value !== null;
  const kitHref = `/brand-kits/${brandKit.id}`;
  const switchId = `${idPrefix}-switch`;
  const logoId = `${idPrefix}-logo`;
  const cornerName = `${idPrefix}-corner`;

  function toggle(checked: boolean) {
    if (!checked) {
      onChange(null);
      return;
    }
    const firstKind = kinds[0];
    if (firstKind) {
      onChange({ logo: firstKind, position: DEFAULT_CORNER });
    }
  }

  return (
    <div>
      <input
        id={switchId}
        type="checkbox"
        checked={enabled}
        disabled={!hasLogos}
        onChange={(e) => toggle(e.target.checked)}
      />
      <label htmlFor={switchId}>Add a logo to the image</label>

      {!hasLogos && (
        <p>
          This Brand Kit has no logos yet. <a href={kitHref}>Add a logo to this kit</a>
        </p>
      )}

      {enabled && value && (
        <>
          <label htmlFor={logoId}>Logo</label>
          <select
            id={logoId}
            value={value.logo}
            onChange={(e) => onChange({ ...value, logo: e.target.value as LogoKind })}
          >
            {kinds.map((kind) => (
              <option key={kind} value={kind}>
                {LOGO_LABELS[kind]}
              </option>
            ))}
          </select>

          <fieldset>
            <legend>Corner</legend>
            {CORNERS.map((corner) => {
              const radioId = `${idPrefix}-${corner.value}`;
              return (
                <span key={corner.value}>
                  <input
                    id={radioId}
                    type="radio"
                    name={cornerName}
                    value={corner.value}
                    checked={value.position === corner.value}
                    onChange={() => onChange({ ...value, position: corner.value })}
                  />
                  <label htmlFor={radioId}>{corner.label}</label>
                </span>
              );
            })}
          </fieldset>
        </>
      )}

      {error?.code === LOGO_MISSING_CODE && (
        <p role="alert">
          {error.message} <a href={kitHref}>Manage logos</a>
        </p>
      )}
    </div>
  );
}
