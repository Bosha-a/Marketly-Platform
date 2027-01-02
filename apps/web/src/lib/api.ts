import { createApiClient } from "@marketly/api-client";
import { safeNext } from "@/lib/auth/safe-next";
import { getPublicEnv } from "@/lib/env";
import { ApiRequestError, NETWORK_ERROR_CODE } from "@/lib/errors";
import { createBrowserSupabase } from "@/lib/supabase/browser";

const REFRESH_LEEWAY_SECONDS = 60;
let suppressAuthRedirectCount = 0;

/**
 * Run `fn` without the automatic sign-in redirect on `401 auth.*`, so the caller can refresh the
 * session and retry once itself. The counter is module-wide: any other request that gets a 401
 * while `fn` is in flight is not redirected either. Keep `fn` to the single request being retried.
 */
export async function withSuppressAuthRedirect<T>(fn: () => Promise<T>): Promise<T> {
  suppressAuthRedirectCount += 1;
  try {
    return await fn();
  } finally {
    suppressAuthRedirectCount = Math.max(0, suppressAuthRedirectCount - 1);
  }
}

/**
 * Force a session refresh. Returns the new access token, or `null` when the session can't be
 * renewed. It doesn't redirect: the caller decides (for example `GenerateForm` sends the user
 * to sign-in), so a failed refresh never triggers two redirects.
 */
export async function refreshAccessToken(): Promise<string | null> {
  const supabase = createBrowserSupabase();
  const { data, error } = await supabase.auth.refreshSession();
  if (error || !data.session) {
    return null;
  }
  return data.session.access_token;
}

export function redirectToSignIn(): void {
  if (typeof window === "undefined") {
    return;
  }
  const currentPath = safeNext(`${window.location.pathname}${window.location.search}`);
  window.location.assign(`/sign-in?next=${encodeURIComponent(currentPath)}`);
}

export async function getAccessToken(): Promise<string | null> {
  const supabase = createBrowserSupabase();
  const { data } = await supabase.auth.getSession();
  const session = data.session;

  if (!session) {
    redirectToSignIn();
    return null;
  }

  const nowSeconds = Math.floor(Date.now() / 1000);
  if (typeof session.expires_at === "number" && session.expires_at - nowSeconds < REFRESH_LEEWAY_SECONDS) {
    const { data: refreshed, error } = await supabase.auth.refreshSession();
    if (error || !refreshed.session) {
      redirectToSignIn();
      return null;
    }
    return refreshed.session.access_token;
  }

  return session.access_token;
}

export const api = createApiClient(getPublicEnv().NEXT_PUBLIC_API_URL, getAccessToken);

api.use({
  // `fetch` rejects only when no reply arrives (offline, DNS, CORS). Keep the reference that was
  // sent, so the user can still quote it.
  onError({ request }) {
    return new ApiRequestError({
      code: NETWORK_ERROR_CODE,
      requestId: request.headers.get("X-Request-ID"),
    });
  },
  async onResponse({ response }) {
    if (response.status === 401) {
      try {
        const body = (await response.clone().json()) as { error?: { code?: string } };
        const code = body.error?.code;
        if (
          suppressAuthRedirectCount === 0 &&
          (code === "auth.token_expired" || code === "auth.invalid_token")
        ) {
          redirectToSignIn();
        }
      } catch {
        // Ignore non-JSON 401 responses.
      }
    }
    return response;
  },
});
