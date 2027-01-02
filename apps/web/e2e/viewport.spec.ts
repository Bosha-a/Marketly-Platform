import { expect, test } from "./fixtures";
import { appRoutes, open, PUBLIC_ROUTES } from "./routes";

const overflow = () => document.documentElement.scrollWidth - document.documentElement.clientWidth;

for (const width of [360, 768, 1440]) {
  test(`nothing scrolls sideways at ${width} px`, async ({ page, seeded }) => {
    await page.setViewportSize({ width, height: 800 });
    for (const [url, heading] of PUBLIC_ROUTES) {
      await open(page, url, heading);
      expect.soft(await page.evaluate(overflow), url).toBe(0);
    }
    await page.context().addCookies(seeded.storageState.cookies);
    for (const [url, heading, ready] of appRoutes(seeded)) {
      await open(page, url, heading, ready);
      expect.soft(await page.evaluate(overflow), url).toBe(0);
    }
  });
}

test("reduced motion stops the loading animation", async ({ signedIn: page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("**/api/v1/brand-kits?*", () => undefined);
  await page.goto("/brand-kits");
  const placeholder = page.getByRole("status", { name: "Loading Brand Kits" }).locator("div").first();
  await expect(placeholder).toHaveCSS("animation-iteration-count", "1");
});
