"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { useBrandKits } from "@/features/brand-kits/useBrandKits";
import { useCredentials } from "@/features/credentials/useCredentials";
import { contentKeys, type ContentPage } from "@/features/library/useLibrary";
import { api } from "@/lib/api";
import { unwrap } from "@/lib/errors";

/** Derived from saved data and never stored, so a step comes back if its item is deleted. */
export function useOnboarding() {
  const credentials = useCredentials().query;
  const brandKits = useBrandKits();
  // Under the library's list key and in its shape, so saves and deletes there update this too.
  const content = useInfiniteQuery<ContentPage, Error>({
    queryKey: [...contentKeys.lists(), "exists"],
    initialPageParam: undefined,
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/content", { params: { query: { limit: 1 } } })),
    getNextPageParam: () => undefined,
  });

  const queries = [credentials, brandKits, content];
  const failed = queries.find((query) => query.isError && !query.data);
  const retry = () => {
    for (const query of queries) {
      if (query.isError) void query.refetch();
    }
  };

  if (failed) {
    return { state: "error" as const, error: failed.error, retry };
  }
  if (!credentials.data || !brandKits.data || !content.data) {
    return { state: "loading" as const };
  }
  const progress = {
    hasKey: credentials.data.some((item) => item.status === "valid"),
    hasBrandKit: brandKits.data.length > 0,
    hasContent: content.data.pages.some((page) => page.items.length > 0),
  };
  const done = progress.hasKey && progress.hasBrandKit && progress.hasContent;
  return { state: done ? ("complete" as const) : ("incomplete" as const), progress };
}
