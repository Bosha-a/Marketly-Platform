import type { Page } from "@playwright/test";
import { expect } from "./fixtures";

export const PUBLIC_ROUTES = [
  ["/sign-in", "Sign in"],
  ["/sign-up", "Create your account"],
  ["/forgot-password", "Reset your password"],
  ["/check-email", "Check your email"],
  ["/auth/error", "Link expired or already used"],
] as const;

/** Each signed-in route with text that shows its data has loaded. */
export const appRoutes = (ids: { kitId: string; contentId: string }) =>
  [
    ["/generate", "Generate a post", "#generate-brief"],
    ["/library", "Library", "article"],
    [`/library/${ids.contentId}`, "Post", "article textarea"],
    ["/brand-kits", "Brand Kits", "main li h2"],
    ["/brand-kits/new", "New Brand Kit", "#kit-name"],
    [`/brand-kits/${ids.kitId}`, /^W+$/, "#kit-name"],
    ["/settings/api-keys", "API keys", "text=Valid"],
    ["/settings/account", "Account", "main"],
    ["/no-such-page", "Page not found", "main"],
  ] as const;

export async function open(page: Page, url: string, heading: string | RegExp, ready = "main") {
  await page.goto(url);
  await expect(
    page.getByRole("heading", { level: 1, name: heading, exact: typeof heading === "string" }),
  ).toBeVisible();
  await expect(page.locator("h1")).toHaveCount(1);
  await expect(page.locator(ready).first()).toBeVisible();
}
