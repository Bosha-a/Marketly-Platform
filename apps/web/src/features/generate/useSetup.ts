"use client";

import { useQuery } from "@tanstack/react-query";
import type { components } from "@marketly/api-client";
import { api } from "@/lib/api";
import { unwrap } from "@/lib/errors";
import { queryKeys } from "@/lib/query";

type BrandKitOut = components["schemas"]["BrandKitOut"];

const PAGE_LIMIT = 50;

async function fetchAllBrandKits(): Promise<BrandKitOut[]> {
  const kits: BrandKitOut[] = [];
  let cursor: string | null = null;
  do {
    const page: components["schemas"]["Page_BrandKitOut_"] = unwrap(
      await api.GET("/api/v1/brand-kits", {
        params: { query: cursor ? { limit: PAGE_LIMIT, cursor } : { limit: PAGE_LIMIT } },
      }),
    );
    kits.push(...page.items);
    cursor = page.next_cursor ?? null;
  } while (cursor);
  return kits;
}

export function useBrandKits() {
  return useQuery({ queryKey: queryKeys.brandKits, queryFn: fetchAllBrandKits });
}

/** Everything the Generate form and the Regenerate dialog offer as choices. */
export function useSetup() {
  const brandKits = useBrandKits();
  const credentials = useQuery({
    queryKey: queryKeys.credentials,
    queryFn: async () => unwrap(await api.GET("/api/v1/credentials")).items,
  });
  const models = useQuery({
    queryKey: queryKeys.models,
    queryFn: async () => unwrap(await api.GET("/api/v1/models")),
  });
  const all = [brandKits, credentials, models];

  return {
    brandKits: brandKits.data,
    credentials: credentials.data,
    models: models.data,
    isLoading: all.some((query) => query.isLoading),
    // A failed background refresh keeps the choices already on screen.
    error: all.find((query) => query.isError && !query.data)?.error ?? null,
    retry: () => {
      for (const query of all) {
        if (query.isError) void query.refetch();
      }
    },
  };
}
