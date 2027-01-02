"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ApiError, components } from "@marketly/api-client";

import {
  api,
  redirectToSignIn,
  refreshAccessToken,
  withSuppressAuthRedirect,
} from "@/lib/api";
import { type GenerationApiClient, useGeneration } from "@/features/generate/useGeneration";
import { refreshModelsAfter } from "@/features/models/useModels";
import { contentKeys } from "./useLibrary";

export type GenerationOut = components["schemas"]["GenerationOut"];
export type RegenerateRequest = components["schemas"]["RegenerateRequest"];

export interface RegenerateApiClient extends GenerationApiClient {
  POST: {
    (
      path: "/api/v1/content/{content_id}/regenerate",
      init: {
        params: { path: { content_id: string } };
        body: RegenerateRequest;
        headers: Record<string, string>;
      },
    ): Promise<{ data?: GenerationOut; error?: ApiError }>;
    (
      path: "/api/v1/generations/{generation_id}/cancel",
      init: { params: { path: { generation_id: string } } },
    ): Promise<{ data?: GenerationOut; error?: ApiError }>;
  };
}

function makeIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `regen-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

export interface UseRegenerateOptions {
  client?: RegenerateApiClient;
  /** `partially_succeeded` means the caption was saved but the image failed. */
  onSucceeded?: (contentId: string, status: "succeeded" | "partially_succeeded") => void;
  /** Forces a session refresh after `401 auth.token_expired`; defaults to `refreshAccessToken`. */
  refreshToken?: () => Promise<string | null>;
}

export function useRegenerate(
  contentId: string,
  options: UseRegenerateOptions = {},
) {
  const apiClient = options.client ?? (api as unknown as RegenerateApiClient);
  const queryClient = useQueryClient();
  const onSucceededRef = useRef(options.onSucceeded);
  onSucceededRef.current = options.onSucceeded;
  const refreshTokenRef = useRef(options.refreshToken ?? refreshAccessToken);
  refreshTokenRef.current = options.refreshToken ?? refreshAccessToken;

  const idemKeyRef = useRef<string | null>(null);
  const keyedBodyRef = useRef<string | null>(null);
  const notifiedIdRef = useRef<string | null>(null);

  const [generationId, setGenerationId] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<ApiError["error"] | null>(null);

  // An identical retry keeps its key, so a lost response can't start two jobs. A changed request
  // needs a new one: the API refuses a key it has seen with a different body.
  const getKey = useCallback((body: RegenerateRequest) => {
    const serialized = JSON.stringify(body);
    if (idemKeyRef.current === null || keyedBodyRef.current !== serialized) {
      idemKeyRef.current = makeIdempotencyKey();
      keyedBodyRef.current = serialized;
    }
    return idemKeyRef.current;
  }, []);

  const reset = useCallback(() => {
    idemKeyRef.current = null;
    notifiedIdRef.current = null;
    setGenerationId(null);
    setIsSubmitting(false);
    setSubmitError(null);
  }, []);

  const submit = useCallback(
    async (body: RegenerateRequest): Promise<GenerationOut | null> => {
      setIsSubmitting(true);
      setSubmitError(null);
      try {
        const idemKey = getKey(body);
        const post = () =>
          apiClient.POST("/api/v1/content/{content_id}/regenerate", {
            params: { path: { content_id: contentId } },
            body,
            headers: { "Idempotency-Key": idemKey },
          });
        let res: Awaited<ReturnType<typeof post>>;
        try {
          // The API wants 360 s of token life (012), more than the client's refresh leeway, so
          // refresh and retry once with the same key instead of redirecting to sign-in.
          res = await withSuppressAuthRedirect(post);
          if (res.error?.error.code === "auth.token_expired") {
            const refreshed = await refreshTokenRef.current();
            if (refreshed) {
              res = await post();
            } else {
              redirectToSignIn();
            }
          }
        } catch {
          // fetch rejects only on network failure; there is no API error body.
          setSubmitError({
            code: "network.unreachable",
            message: "We couldn't reach the server. Check your connection and try again.",
            details: {},
            request_id: "",
          });
          return null;
        }
        if (res.error || !res.data) {
          refreshModelsAfter(queryClient, res.error?.error.code ?? "");
          setSubmitError(
            res.error?.error ?? {
              code: "internal.error",
              message: "Could not start regeneration.",
              details: {},
              request_id: "",
            },
          );
          return null;
        }
        setGenerationId(res.data.id);
        return res.data;
      } finally {
        setIsSubmitting(false);
      }
    },
    [apiClient, contentId, getKey, queryClient],
  );

  const polled = useGeneration(generationId, { client: apiClient });
  const savedStatus =
    polled.generation?.status === "succeeded" ||
    polled.generation?.status === "partially_succeeded"
      ? polled.generation.status
      : null;
  const newContentId = savedStatus ? (polled.generation?.content_id ?? null) : null;

  useEffect(() => {
    if (!newContentId || !savedStatus || notifiedIdRef.current === newContentId) {
      return;
    }
    notifiedIdRef.current = newContentId;
    void queryClient.invalidateQueries({ queryKey: contentKeys.lists() });
    // The other versions list the new one too.
    void queryClient.invalidateQueries({ queryKey: contentKeys.details() });
    onSucceededRef.current?.(newContentId, savedStatus);
  }, [newContentId, savedStatus, queryClient]);

  return {
    submit,
    reset,
    isSubmitting,
    submitError,
    generationId,
    generation: polled.generation,
    newContentId,
    isPolling: polled.isLoading,
    pollError: polled.error,
    timedOut: polled.timedOut,
    cancel: polled.cancel,
    isCanceling: polled.isCanceling,
    cancelError: polled.cancelError,
  };
}
