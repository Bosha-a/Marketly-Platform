import type { Locator, Page } from "@playwright/test";
import { expect, FAKE_KEY, PASSWORD, test } from "./fixtures";

/** Presses Tab until the target has focus, and checks that the focus can be seen. */
async function tabTo(page: Page, target: Locator) {
  await expect(target).toBeVisible();
  for (let presses = 0; presses < 60; presses += 1) {
    if (await target.evaluate((element) => element === document.activeElement)) {
      const visible = await target.evaluate((element) => {
        // The brief shows focus on the bubble around it.
        const style = getComputedStyle(element.closest(".bubble") ?? element);
        return (
          (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) ||
          style.boxShadow !== "none"
        );
      });
      expect(visible, `focus is visible on ${target}`).toBe(true);
      return;
    }
    await page.keyboard.press("Tab");
  }
  throw new Error(`Tab never reached ${target}`);
}

async function press(page: Page, target: Locator) {
  await tabTo(page, target);
  await page.keyboard.press("Enter");
}

async function type(page: Page, label: string, text: string) {
  await tabTo(page, page.getByLabel(label, { exact: true }));
  await page.keyboard.type(text);
}

async function choose(page: Page, label: string, letter: string) {
  const select = page.getByLabel(label, { exact: true });
  await tabTo(page, select);
  await page.keyboard.type(letter);
  await expect(select).not.toHaveValue("");
}

test("sign in and make a first post with the keyboard only", async ({ page, newUser }) => {
  const button = (name: string) => page.getByRole("button", { name, exact: true });
  const link = (name: string) => page.getByRole("link", { name, exact: true });

  await page.goto("/sign-in");
  await type(page, "Email", newUser.email);
  await type(page, "Password", PASSWORD);
  await page.keyboard.press("Enter");

  await press(page, link("Add an API key"));
  await press(page, button("Add key for Gemini"));
  await type(page, "Paste your Gemini API key", FAKE_KEY);
  await page.keyboard.press("Enter");
  await expect(page.getByText("Valid", { exact: true })).toBeVisible();

  // A dialog keeps the focus inside, and gives it back.
  const remove = button("Remove Gemini key");
  await press(page, remove);
  await expect(button("Cancel")).toBeFocused();
  for (let presses = 0; presses < 4; presses += 1) {
    await page.keyboard.press("Tab");
    expect(
      await page.evaluate(
        () =>
          document.activeElement === document.body ||
          document.activeElement?.closest("dialog") !== null,
      ),
    ).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(remove).toBeFocused();

  await press(page, link("Brand Kits"));
  await press(page, link("Create your first Brand Kit"));
  await type(page, "Name", "Cedar");
  await type(page, "Heading font", "Georgia");
  await type(page, "Body font", "Arial");
  await press(page, button("Create"));
  await expect(page.getByText("Brand Kit created.")).toBeVisible();

  await press(page, link("Generate"));
  await type(page, "Brief", "Fresh bread every Friday.");
  await choose(page, "Brand Kit", "Ced");
  await choose(page, "Platform", "Inst");
  await choose(page, "Provider", "G");
  await choose(page, "Text model", "F");
  await choose(page, "Image model", "F");
  await press(page, page.locator("main form button[type=submit]"));
  await expect(page.getByRole("region", { name: "Generated result" })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByText("Three steps to your first post")).toHaveCount(0);
});
