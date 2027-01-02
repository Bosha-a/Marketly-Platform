"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { components } from "@marketly/api-client";
import { api } from "@/lib/api";
import { ApiRequestError, unwrap } from "@/lib/errors";
import { queryKeys } from "@/lib/query";
import type { Provider } from "./providers";

export type CredentialStatus = components["schemas"]["CredentialStatus"];

export function useCredentials() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: queryKeys.credentials,
    queryFn: async () => unwrap(await api.GET("/api/v1/credentials")).items,
  });

  /** Runs the change, then reloads the statuses whether or not it worked: a failed check can
   *  still have saved the key. */
  async function thenReload<T>(change: () => Promise<T>): Promise<T> {
    try {
      return await change();
    } finally {
      await queryClient.invalidateQueries({ queryKey: queryKeys.credentials });
    }
  }

  return {
    query,
    // Not a React Query mutation: those keep their input, and a key must never stay in memory.
    save: (provider: Provider, apiKey: string) =>
      thenReload(async () =>
        unwrap(
          await api.PUT("/api/v1/credentials/{provider}", {
            params: { path: { provider } },
            body: { api_key: apiKey },
          }),
        ),
      ),
    verify: (provider: Provider) =>
      thenReload(async () =>
        unwrap(
          await api.POST("/api/v1/credentials/{provider}/verify", {
            params: { path: { provider } },
          }),
        ),
      ),
    remove: (provider: Provider) =>
      thenReload(async () => {
        const result = await api.DELETE("/api/v1/credentials/{provider}", {
          params: { path: { provider } },
        });
        if (result.error) {
          try {
            unwrap(result);
          } catch (error) {
            // Already removed, for example in another tab, is what the user wanted.
            if (!(error instanceof ApiRequestError && error.code === "credentials.not_found")) {
              throw error;
            }
          }
        }
      }),
  };
}
