import { randomUUID } from "node:crypto";
import { deleteUser, emailLink, expect, PASSWORD, signIn, submitSignIn, test } from "./fixtures";

test("a confirmation link works after a button press and signs nobody in", async ({ page }) => {
  const email = `e2e-${randomUUID()}@marketly.example`;
  const { id, path } = await emailLink("signup", email);
  try {
    await page.goto(path);
    await page.reload(); // Opening it, even twice, does not use it up.
    await page.getByRole("button", { name: "Confirm email" }).click();
    await expect(page.getByText("Email confirmed. Sign in to continue.")).toBeVisible();
    await page.goto("/generate");
    await expect(page).toHaveURL(/\/sign-in/);
    await submitSignIn(page, { id, email });
    await page.waitForURL("**/generate");
  } finally {
    await deleteUser({ id, email });
  }
});

test("someone else's confirmation link leaves the current account signed in", async ({
  page,
  newUser,
}) => {
  const email = `e2e-${randomUUID()}@marketly.example`;
  const { id, path } = await emailLink("signup", email);
  try {
    await signIn(page, newUser);
    await page.goto(path);
    await page.getByRole("button", { name: "Confirm email" }).click();
    await page.waitForURL((url) => url.pathname !== "/auth/confirm");
    await page.goto("/settings/account");
    await expect(page.getByRole("main").getByText(newUser.email)).toBeVisible();
  } finally {
    await deleteUser({ id, email });
  }
});

test("a reset link sets a new password, then asks for a new sign-in", async ({ page, newUser }) => {
  const { path } = await emailLink("recovery", newUser.email);
  await page.goto(path);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("main").getByText(newUser.email)).toBeVisible();
  const field = page.getByLabel("New password");
  await field.fill("onlyletters");
  await page.getByRole("button", { name: "Update password" }).click();
  await expect(page.getByText("Password must include a letter and a number")).toBeVisible();
  await field.fill(`${PASSWORD}-new`);
  await page.getByRole("button", { name: "Update password" }).click();
  await expect(page.getByText("Your password was updated. Sign in with it.")).toBeVisible();
  await page.goto("/generate");
  await expect(page).toHaveURL(/\/sign-in/);
});
