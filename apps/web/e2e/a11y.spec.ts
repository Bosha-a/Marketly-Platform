import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, force, test } from "./fixtures";
import { appRoutes, open, PUBLIC_ROUTES } from "./routes";

/** No serious or critical accessibility problem, in the light and the dark theme (FE-AC1). */
async function check(page: Page) {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    const { violations } = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
      .analyze();
    const serious = violations
      .filter(({ impact }) => impact === "serious" || impact === "critical")
      .map(({ id, nodes }) => `${colorScheme} ${id}: ${nodes.map((n) => n.html.slice(0, 160)).join(" | ")}`);
    expect.soft(serious, page.url()).toEqual([]);
  }
}

test("signed-out pages", async ({ page }) => {
  const titles = new Set<string>();
  for (const [url, heading] of PUBLIC_ROUTES) {
    await open(page, url, heading);
    await check(page);
    titles.add(await page.title());
  }
  expect(titles.size).toBe(PUBLIC_ROUTES.length);
});

test("signed-in pages with data", async ({ signedIn: page, seeded }) => {
  const titles = new Set<string>();
  const routes = appRoutes(seeded);
  for (const [url, heading, ready] of routes) {
    await open(page, url, heading, ready);
    await check(page);
    titles.add(await page.title());
  }
  expect(titles.size).toBe(routes.length);
});

const LISTS = [
  ["/library", "Library", "content?*"],
  ["/brand-kits", "Brand Kits", "brand-kits?*"],
  ["/settings/api-keys", "API keys", "credentials"],
] as const;

for (const state of ["loading", "empty", "error"] as const) {
  test(`lists while ${state}`, async ({ signedIn: page }) => {
    for (const [url, heading, path] of LISTS) {
      await page.goto("/settings/account");
      await force(page, path, state);
      await open(page, url, heading);
      if (state === "error") {
        // Two automatic retries come first.
        await expect(page.getByRole("button", { name: "Retry" }).first()).toBeVisible();
        await expect(page.getByText(/Reference: 0{8}/).first()).toBeVisible();
      }
      await check(page);
      await page.unrouteAll({ behavior: "ignoreErrors" });
    }
  });
}

test("open dialogs and the profile list", async ({ signedIn: page, seeded }) => {
  const dialogs = [
    [`/library/${seeded.contentId}`, "Post", "Delete"],
    [`/library/${seeded.contentId}`, "Post", "Regenerate"],
    ["/brand-kits", "Brand Kits", /^Delete W/],
    ["/settings/api-keys", "API keys", "Remove Gemini key"],
  ] as const;
  for (const [url, heading, button] of dialogs) {
    await open(page, url, heading);
    await page.getByRole("button", { name: button, exact: typeof button === "string" }).first().click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await check(page);
  }
});
