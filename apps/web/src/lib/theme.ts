export const THEME_COOKIE = "theme";
export type Theme = "light" | "dark";

/** `null` means no choice yet, so the page follows the device setting. */
export function parseTheme(value: string | undefined): Theme | null {
  return value === "light" || value === "dark" ? value : null;
}
