import type { components } from "@marketly/api-client";

type Platform = components["schemas"]["Platform"];

export const PLATFORM_LABELS: Record<Platform, string> = {
  facebook: "Facebook",
  instagram: "Instagram",
  linkedin: "LinkedIn",
};

export const PREVIEW_LENGTH = 140;

/** Caption search bounds, matching `ContentFilters.q` in the API (2–200 characters). */
export const SEARCH_MIN_LENGTH = 2;
export const SEARCH_MAX_LENGTH = 200;

/**
 * First `length` code points of `text`, matching the API's `caption_preview`. `String.slice`
 * counts UTF-16 units and can cut an emoji in half.
 */
export function previewOf(text: string, length: number = PREVIEW_LENGTH): string {
  const codePoints = Array.from(text);
  return codePoints.length <= length ? text : codePoints.slice(0, length).join("");
}

/**
 * The viewer's calendar date for an ISO timestamp. The API sends UTC, and slicing the string
 * would show the wrong day for anyone far from UTC.
 */
export function formatLocalDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(date);
}
