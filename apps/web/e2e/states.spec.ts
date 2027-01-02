import { expect, signIn, submitSignIn, test } from "./fixtures";

test("a lost connection shows a plain message and a reference, and Retry recovers", async ({
  signedIn: page,
}) => {
  await page.goto("/settings/account");
  await page.route("**/api/v1/content?*", (route) => route.abort());
  await page.getByRole("link", { name: "Library", exact: true }).click();
  const main = page.getByRole("main");
  await expect(main.getByText(/We couldn't reach the server/).first()).toBeVisible();
  await expect(main.getByText(/Reference: \S+/).first()).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await main.getByRole("button", { name: "Retry" }).first().click();
  await expect(page.locator("article").first()).toBeVisible();
});

test("an ended session goes to sign-in, then back to the same page", async ({ page, newUser }) => {
  await signIn(page, newUser);
  await page.goto("/brand-kits");
  await expect(page.getByRole("link", { name: "Create your first Brand Kit" })).toBeVisible();
  await page.context().clearCookies();
  await page.getByRole("link", { name: "Create your first Brand Kit" }).click();
  await page.waitForURL(/\/sign-in\?next=/);
  await submitSignIn(page, newUser);
  await page.waitForURL("**/brand-kits/new");
});
