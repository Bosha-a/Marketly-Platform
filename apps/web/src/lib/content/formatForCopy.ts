import type { components } from "@marketly/api-client";

export type Platform = components["schemas"]["Platform"];

/**
 * Format a post's caption and hashtags for copying to the clipboard.
 * Keeps `platform` for future platform-specific copy divergence.
 */
export function formatForCopy(
  caption: string,
  hashtags: readonly string[],
  platform: Platform,
): string {
  void platform;
  const seen = new Set<string>();
  const normalized: string[] = [];

  for (const raw of hashtags) {
    const body = raw.trim().replace(/^#+/, "").trim();
    if (!body) {
      continue;
    }
    const key = body.toLowerCase();
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);
    normalized.push(`#${body}`);
  }

  if (normalized.length === 0) {
    return caption;
  }
  return `${caption}\n\n${normalized.join(" ")}`;
}
