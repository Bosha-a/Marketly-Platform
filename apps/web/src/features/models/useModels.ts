"use client";

import { useQuery, type QueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { unwrap } from "@/lib/errors";
import { queryKeys } from "@/lib/query";

export function useModels() {
  return useQuery({
    queryKey: queryKeys.models,
    queryFn: async () => unwrap(await api.GET("/api/v1/models")),
  });
}

/** The list on screen is out of date when the API says a chosen model was withdrawn. */
export function refreshModelsAfter(queryClient: QueryClient, errorCode: string): void {
  if (errorCode === "model.disabled" || errorCode === "model.unknown") {
    void queryClient.invalidateQueries({ queryKey: queryKeys.models });
  }
}
