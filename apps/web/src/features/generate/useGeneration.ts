"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ApiError, components } from "@marketly/api-client";

import { api } from "@/lib/api";

export type GenerationOut = components["schemas"]["GenerationOut"];
export type GenerationStatus = GenerationOut["status"];

export const POLL_INTERVAL_MS = 2_000;
export const POLL_TIMEOUT_MS = 300_000;

const TERMINAL_STATUSES = new Set<GenerationStatus>([
  "succeeded",
  "partially_succeeded",
  "failed",
  "canceled",
]);

export function isTerminalStatus(status: GenerationStatus | undefined): boolean {
  return status !== undefined && TERMINAL_STATUSES.has(status);
}

export interface GenerationApiClient {
  GET: (
    path: "/api/v1/generations/{generation_id}",
    init: { params: { path: { generation_id: string } } },
  ) => Promise<{ data?: GenerationOut; error?: ApiError }>;
  POST: (
    path: "/api/v1/generations/{generation_id}/cancel",
    init: { params: { path: { generation_id: string } } },
  ) => Promise<{ data?: GenerationOut; error?: ApiError }>;
}

export interface UseGenerationOptions {
  client?: GenerationApiClient;
}

export function useGeneration(
  generationId: string | null,
  options: UseGenerationOptions = {},
) {
  const client: GenerationApiClient = options.client ?? (api as unknown as GenerationApiClient);
  const queryClient = useQueryClient();

  // Keyed by generation id, so a timeout on one generation never blocks polling for the next.
  const [timedOutId, setTimedOutId] = useState<string | null>(null);
  const timedOut = generationId !== null && timedOutId === generationId;
  const startedAtRef = useRef<number | null>(null);
  const activeIdRef = useRef<string | null>(null);

  if (activeIdRef.current !== generationId) {
    activeIdRef.current = generationId;
    startedAtRef.current = generationId ? Date.now() : null;
  }

  const query = useQuery<GenerationOut, Error>({
    queryKey: ["generation", generationId],
    enabled: Boolean(generationId) && !timedOut,
    queryFn: async () => {
      if (!generationId) {
        throw new Error("No generationId provided.");
      }
      const res = await client.GET("/api/v1/generations/{generation_id}", {
        params: { path: { generation_id: generationId } },
      });
      if (res.error || !res.data) {
        throw new Error(res.error?.error.message ?? "Failed to fetch generation status.");
      }
      return res.data;
    },
    refetchInterval: (q) => {
      const status = q.state.data?.status;
      if (isTerminalStatus(status)) {
        return false;
      }
      const startedAt = startedAtRef.current;
      if (startedAt !== null && Date.now() - startedAt >= POLL_TIMEOUT_MS) {
        return false;
      }
      return POLL_INTERVAL_MS;
    },
    refetchIntervalInBackground: false,
  });

  const terminal = isTerminalStatus(query.data?.status);

  useEffect(() => {
    if (terminal || !generationId) {
      return;
    }
    const elapsed = startedAtRef.current !== null ? Date.now() - startedAtRef.current : 0;
    const remaining = Math.max(0, POLL_TIMEOUT_MS - elapsed);
    const timer = setTimeout(() => {
      setTimedOutId(generationId);
    }, remaining);
    return () => {
      clearTimeout(timer);
    };
  }, [generationId, terminal]);

  const cancelMutation = useMutation<GenerationOut, Error>({
    mutationFn: async () => {
      if (!generationId) {
        throw new Error("No generationId provided.");
      }
      const res = await client.POST("/api/v1/generations/{generation_id}/cancel", {
        params: { path: { generation_id: generationId } },
      });
      if (res.error || !res.data) {
        throw new Error(res.error?.error.message ?? "Could not cancel generation.");
      }
      return res.data;
    },
    onSuccess: (updated) => {
      queryClient.setQueryData(["generation", generationId], updated);
    },
  });

  const cancel = useCallback(() => {
    if (!generationId || terminal) {
      return;
    }
    cancelMutation.mutate();
  }, [cancelMutation, generationId, terminal]);

  return {
    generation: query.data,
    isLoading: query.isLoading,
    error: query.error,
    timedOut: timedOut && !terminal,
    cancel,
    isCanceling: cancelMutation.isPending,
    cancelError: cancelMutation.error,
  };
}
