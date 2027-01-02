import type { ApiError } from "@marketly/api-client";

export const GENERIC_MESSAGE = "Something went wrong. Try again.";
export const NETWORK_ERROR_CODE = "network.unreachable";

/** One plain message per public error code (FR-008). Keep in step with `apps/api/app/errors.py`. */
export const ERROR_MESSAGES: Readonly<Record<string, string>> = {
  [NETWORK_ERROR_CODE]: "We couldn't reach the server. Check your connection and try again.",
  "request.malformed": "We couldn't read that request. Refresh the page and try again.",
  "pagination.invalid_cursor": "This list has changed. Refresh the page to see the latest.",
  "auth.missing_token": "Sign in to continue.",
  "auth.invalid_token": "Your session isn't valid. Sign in again.",
  "auth.token_expired": "Your session has expired. Sign in again.",
  "route.not_found": "We couldn't find that.",
  "method.not_allowed": "That action isn't available.",
  "idempotency.key_reused": "That request was already sent. Refresh the page and try again.",
  "request.too_large": "That's too large to send. Make it smaller and try again.",
  "request.unsupported_media_type": "That file type isn't supported.",
  "validation.failed": "Some details need fixing. Check the form and try again.",
  "rate_limited.per_minute": "Too many requests. Wait a minute and try again.",
  "rate_limited.concurrent": "Another post is still being made. Wait for it to finish.",
  "credentials.bad_format": "That doesn't look like a key from this provider.",
  "credentials.missing": "Add an API key for this provider first.",
  "credentials.invalid": "Your API key isn't working. Check it or replace it.",
  "credentials.not_found": "There is no saved key for this provider.",
  "provider.invalid_credentials": "The provider refused your API key. Check it or replace it.",
  "provider.quota_exceeded": "Your provider account has no credit left.",
  "provider.content_blocked": "The provider blocked this brief. Reword it and try again.",
  "provider.model_unavailable": "This model isn't available to your provider account.",
  "provider.timeout": "The provider took too long to reply. Try again.",
  "provider.unavailable": "The provider is unavailable right now. Try again later.",
  "provider.rate_limited": "The provider is limiting requests. Wait a moment and try again.",
  "provider.bad_response": "The provider sent a reply we couldn't use. Try again.",
  "model.unknown": "That model doesn't exist. Choose another one.",
  "model.disabled": "That model is no longer offered. Choose another one.",
  "model.provider_mismatch": "That model belongs to another provider. Choose another one.",
  "brand_kit.not_found": "That Brand Kit no longer exists.",
  "brand_kit.limit_reached": "You've reached the Brand Kit limit. Delete one to add another.",
  "brand_kit.name_taken": "You already have a Brand Kit with this name.",
  "brand_kit.logo_missing": "This Brand Kit doesn't have the selected logo.",
  "storage.limit_reached":
    "Your image storage is full. Delete some posts with images, or generate a caption only.",
  "asset.too_large": "That image is too large.",
  "asset.unsupported_type": "That image type isn't supported.",
  "asset.not_found": "That image no longer exists.",
  "generation.not_cancelable": "This post can't be canceled now.",
  "generation.terminal": "This post has already finished.",
  "generation.interrupted": "This post was interrupted. Generate it again.",
  "content.not_found": "That post no longer exists.",
  "content.source_deleted": "The original post was deleted.",
  "internal.error": GENERIC_MESSAGE,
  not_implemented: "That isn't available yet.",
};

export class ApiRequestError extends Error {
  readonly code: string;
  readonly requestId: string | null;
  readonly status: number | null;
  readonly details: Record<string, unknown>;

  constructor(init: {
    code: string;
    requestId?: string | null;
    status?: number | null;
    details?: Record<string, unknown>;
  }) {
    super(ERROR_MESSAGES[init.code] ?? GENERIC_MESSAGE);
    this.name = "ApiRequestError";
    this.code = init.code;
    this.requestId = init.requestId || null;
    this.status = init.status ?? null;
    this.details = init.details ?? {};
  }
}

/** The data of an API result, or a thrown `ApiRequestError` with the code and reference. */
export function unwrap<T>(result: { data?: T; error?: unknown; response?: Response }): T {
  if (result.data !== undefined && result.error === undefined) {
    return result.data;
  }
  const body = (result.error as Partial<ApiError> | undefined)?.error;
  throw new ApiRequestError({
    code: typeof body?.code === "string" ? body.code : "internal.error",
    requestId: body?.request_id ?? result.response?.headers.get("X-Request-ID") ?? null,
    status: result.response?.status ?? null,
    details: body?.details,
  });
}

/** The message and reference as one line, for places that show plain text. */
export function errorText(error: unknown): string {
  const { message, requestId } = messageFor(error);
  return requestId ? `${message} Reference: ${requestId}` : message;
}

/** What to show for any thrown value. Unknown errors never expose their own text. */
export function messageFor(error: unknown): { message: string; requestId: string | null } {
  if (error instanceof ApiRequestError) {
    return {
      message: ERROR_MESSAGES[error.code] ?? GENERIC_MESSAGE,
      requestId: error.requestId,
    };
  }
  return { message: GENERIC_MESSAGE, requestId: null };
}
