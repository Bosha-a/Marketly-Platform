import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test as base, expect, type Page } from "@playwright/test";

const API = "http://127.0.0.1:8000/api/v1";
export const PASSWORD = "E2e-only-password-1!";
/** Accepted only by an API started with FAKE_PROVIDERS=true. */
export const FAKE_KEY = "fake-e2e-key-000000000001";
export const LONG_KIT_NAME = "W".repeat(60);
export const LONG_CAPTION = `${"x".repeat(300)} قهوة الشتاء رجعت #Cairo`;

const env = Object.fromEntries(
  readFileSync(path.resolve(__dirname, "../../api/.env"), "utf8")
    .split(/\r?\n/)
    .filter((line) => /^[A-Z_]+=/.test(line))
    .map((line) => {
      const at = line.indexOf("=");
      return [line.slice(0, at), line.slice(at + 1).replace(/^"|"$/g, "")];
    }),
) as Record<string, string>;
const SUPABASE = env.SUPABASE_URL ?? "";

// The service-role key can create and delete any user, so it must never reach a shared project.
if (!["127.0.0.1", "localhost", "[::1]"].includes(new URL(SUPABASE).hostname)) {
  throw new Error("The browser tests only run against a local Supabase.");
}

async function call<T>(
  method: string,
  url: string,
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<T> {
  const response = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  if (!response.ok) {
    throw new Error(`${method} ${url}: ${response.status} ${text}`);
  }
  return (text ? JSON.parse(text) : undefined) as T;
}

const admin = {
  apikey: env.SUPABASE_SERVICE_ROLE_KEY ?? "",
  Authorization: `Bearer ${env.SUPABASE_SERVICE_ROLE_KEY}`,
};

export interface TestUser {
  id: string;
  email: string;
}

async function createUser(): Promise<TestUser> {
  const email = `e2e-${randomUUID()}@marketly.example`;
  const { id } = await call<{ id: string }>(
    "POST",
    `${SUPABASE}/auth/v1/admin/users`,
    { email, password: PASSWORD, email_confirm: true },
    admin,
  );
  return { id, email };
}

/** The path of the link that Auth would email. A `signup` link also creates the account. */
export async function emailLink(
  type: "signup" | "recovery",
  email: string,
): Promise<{ id: string; path: string }> {
  const link = await call<{ id: string; hashed_token: string }>(
    "POST",
    `${SUPABASE}/auth/v1/admin/generate_link`,
    { type, email, ...(type === "signup" && { password: PASSWORD }) },
    admin,
  );
  const linkType = type === "signup" ? "email" : "recovery";
  return { id: link.id, path: `/auth/confirm?token_hash=${link.hashed_token}&type=${linkType}` };
}

export const deleteUser = (user: TestUser) =>
  call("DELETE", `${SUPABASE}/auth/v1/admin/users/${user.id}`, undefined, admin);

/** A key, a kit with the longest name, and a post with a long unbroken caption. */
async function seed(user: TestUser): Promise<{ kitId: string; contentId: string }> {
  const { access_token } = await call<{ access_token: string }>(
    "POST",
    `${SUPABASE}/auth/v1/token?grant_type=password`,
    { email: user.email, password: PASSWORD },
    { apikey: env.SUPABASE_ANON_KEY ?? "" },
  );
  const auth = { Authorization: `Bearer ${access_token}` };
  await call("PUT", `${API}/credentials/gemini`, { api_key: FAKE_KEY }, auth);
  const font = { family: "Noto Sans", fallback: "sans-serif" };
  const kit = await call<{ id: string }>(
    "POST",
    `${API}/brand-kits`,
    {
      name: LONG_KIT_NAME,
      colors: Array.from({ length: 10 }, (_, index) => ({
        hex: "#7C3AED",
        role: index === 0 ? "primary" : "accent",
      })),
      fonts: { heading: font, body: font },
    },
    auth,
  );
  let generation = await call<{ id: string; status: string; content_id: string | null }>(
    "POST",
    `${API}/generations`,
    {
      brand_kit_id: kit.id,
      platform: "instagram",
      provider: "gemini",
      text_model: "fake-text-gemini",
      image_model: "fake-image-gemini",
      brief: "Winter blend is back.",
      goal: "promotion",
      call_to_action: null,
      include_hashtags: true,
      output: "caption_and_image",
      logo_overlay: null,
    },
    { ...auth, "Idempotency-Key": randomUUID() },
  );
  await expect
    .poll(
      async () => {
        generation = await call("GET", `${API}/generations/${generation.id}`, undefined, auth);
        return generation.status;
      },
      { timeout: 30_000 },
    )
    .toBe("succeeded");
  const contentId = generation.content_id!;
  await call("PATCH", `${API}/content/${contentId}`, { caption: LONG_CAPTION }, auth);
  return { kitId: kit.id, contentId };
}

/** Fills in the sign-in page that is already open. */
export async function submitSignIn(page: Page, user: TestUser): Promise<void> {
  await page.getByLabel("Email").fill(user.email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

export async function signIn(page: Page, user: TestUser): Promise<void> {
  await page.goto("/sign-in");
  await submitSignIn(page, user);
  await page.waitForURL("**/generate");
}

/** Makes one API list stay loading, come back empty, or fail. */
export async function force(page: Page, path: string, state: "loading" | "empty" | "error") {
  await page.route(`${API}/${path}`, async (route) => {
    if (state === "loading") {
      return; // Never answered.
    }
    await route.fulfill({
      status: state === "empty" ? 200 : 500,
      headers: {
        "Access-Control-Allow-Origin": new URL(page.url()).origin,
        "Access-Control-Allow-Credentials": "true",
      },
      json:
        state === "empty"
          ? { items: [], next_cursor: null }
          : {
              error: {
                code: "internal.error",
                message: "x",
                details: {},
                request_id: "00000000-0000-4000-8000-000000000001",
              },
            },
    });
  });
}

interface WorkerData {
  user: TestUser;
  kitId: string;
  contentId: string;
  storageState: Awaited<ReturnType<ReturnType<Page["context"]>["storageState"]>>;
}

export const test = base.extend<
  { newUser: TestUser; signedIn: Page; failOnPolicyViolation: void },
  { seeded: WorkerData }
>({
  seeded: [
    async ({ browser }, use, { project }) => {
      const user = await createUser();
      try {
        const data = await seed(user);
        const page = await browser.newPage({ baseURL: project.use.baseURL });
        await signIn(page, user);
        const storageState = await page.context().storageState();
        await page.close();
        await use({ user, ...data, storageState });
      } finally {
        await deleteUser(user);
      }
    },
    { scope: "worker" },
  ],
  newUser: async ({}, use) => {
    const user = await createUser();
    await use(user);
    await deleteUser(user);
  },
  /** A page signed in as the seeded user. */
  signedIn: async ({ page, seeded }, use) => {
    await page.context().addCookies(seeded.storageState.cookies);
    await use(page);
  },
  failOnPolicyViolation: [
    async ({ page }, use) => {
      const violations: string[] = [];
      page.on("console", (message) => {
        if (message.text().includes("Content Security Policy")) {
          violations.push(message.text());
        }
      });
      await use();
      expect(violations).toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
