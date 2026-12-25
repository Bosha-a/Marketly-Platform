"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useCallback, useMemo, useState } from "react";
import type { ApiError, components } from "@marketly/api-client";

import { api } from "@/lib/api";
import { SEARCH_MAX_LENGTH, SEARCH_MIN_LENGTH } from "./display";

export { SEARCH_MAX_LENGTH, SEARCH_MIN_LENGTH };

export type Platform = components["schemas"]["Platform"];
export type ContentListItem = components["schemas"]["ContentListItem"];
export type ContentPage = components["schemas"]["Page_ContentListItem_"];

export interface LibraryFiltersState {
  platform?: Platform;
  brand_kit_id?: string;
  favorite?: boolean;
  created_from?: string;
  created_to?: string;
  q?: string;
}

export interface LibraryListQuery {
  limit?: number;
  cursor?: string | null;
  platform?: Platform | null;
  brand_kit_id?: string | null;
  favorite?: boolean | null;
  created_from?: string | null;
  created_to?: string | null;
  q?: string | null;
}

export interface LibraryApiClient {
  GET: (
    path: "/api/v1/content",
    init: { params: { query?: LibraryListQuery } },
  ) => Promise<{ data?: ContentPage; error?: ApiError }>;
}

const VALID_PLATFORMS = new Set<Platform>(["facebook", "instagram", "linkedin"]);
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Signed image links expire after 10 minutes (`CONTENT_SIGNED_URL_TTL_S` in the API), so screens
 * that stay open renew them a little earlier.
 */
export const SIGNED_URL_REFRESH_MS = 8 * 60 * 1000;

/** Query keys: lists and details live under one root so a delete can update both. */
export const contentKeys = {
  all: ["content"] as const,
  lists: () => ["content", "list"] as const,
  list: (filters: LibraryFiltersState) => ["content", "list", filters] as const,
  details: () => ["content", "detail"] as const,
  detail: (id: string) => ["content", "detail", id] as const,
};

function isValidIsoDate(value: string): boolean {
  return /^\d{4}-\d{2}-\d{2}T/.test(value) && !Number.isNaN(Date.parse(value));
}

function isUsableSearch(q: string | undefined): q is string {
  return (
    typeof q === "string" &&
    q.trim().length >= SEARCH_MIN_LENGTH &&
    q.length <= SEARCH_MAX_LENGTH
  );
}

export function filtersFromSearchParams(search: string): LibraryFiltersState {
  const params = new URLSearchParams(search);
  const next: LibraryFiltersState = {};

  const platform = params.get("platform");
  if (platform && VALID_PLATFORMS.has(platform as Platform)) {
    next.platform = platform as Platform;
  }

  const kitId = params.get("brand_kit_id");
  if (kitId && UUID_PATTERN.test(kitId)) {
    next.brand_kit_id = kitId;
  }

  const favorite = params.get("favorite");
  if (favorite === "true") {
    next.favorite = true;
  } else if (favorite === "false") {
    next.favorite = false;
  }

  const createdFrom = params.get("created_from");
  if (createdFrom && isValidIsoDate(createdFrom)) {
    next.created_from = createdFrom;
  }

  const createdTo = params.get("created_to");
  if (createdTo && isValidIsoDate(createdTo)) {
    next.created_to = createdTo;
  }

  // The API refuses an empty range (422); drop it rather than show an error page.
  if (
    next.created_from &&
    next.created_to &&
    Date.parse(next.created_from) >= Date.parse(next.created_to)
  ) {
    delete next.created_from;
    delete next.created_to;
  }

  const q = params.get("q");
  if (q !== null && isUsableSearch(q)) {
    next.q = q;
  }

  return next;
}

export function filtersToSearchParams(filters: LibraryFiltersState): URLSearchParams {
  const params = new URLSearchParams();
  if (filters.platform) {
    params.set("platform", filters.platform);
  }
  if (filters.brand_kit_id) {
    params.set("brand_kit_id", filters.brand_kit_id);
  }
  if (typeof filters.favorite === "boolean") {
    params.set("favorite", String(filters.favorite));
  }
  if (filters.created_from) {
    params.set("created_from", filters.created_from);
  }
  if (filters.created_to) {
    params.set("created_to", filters.created_to);
  }
  if (isUsableSearch(filters.q)) {
    params.set("q", filters.q);
  }
  return params;
}

export interface UseLibraryOptions {
  client?: LibraryApiClient;
  limit?: number;
  initialFilters?: LibraryFiltersState;
}

export function useLibrary(options: UseLibraryOptions = {}) {
  const apiClient = options.client ?? (api as unknown as LibraryApiClient);
  const limit = options.limit ?? 20;

  // Read the URL through Next so the server render and the first client render agree; reading
  // `window.location` here would give the server `{}` and the client the real filters, a
  // hydration mismatch. Outside the app router (tests) this is null. A page that uses this hook
  // needs a <Suspense> boundary (Next's rule for useSearchParams).
  const searchParams = useSearchParams();
  const [filters, setFiltersState] = useState<LibraryFiltersState>(() => {
    if (options.initialFilters) {
      return options.initialFilters;
    }
    return searchParams ? filtersFromSearchParams(searchParams.toString()) : {};
  });

  const setFilters = useCallback((next: LibraryFiltersState) => {
    setFiltersState(next);
    if (typeof window !== "undefined") {
      const qs = filtersToSearchParams(next).toString();
      const targetUrl = qs
        ? `${window.location.pathname}?${qs}`
        : window.location.pathname;
      window.history.replaceState(null, "", targetUrl);
    }
  }, []);

  const query = useInfiniteQuery<ContentPage, Error>({
    queryKey: contentKeys.list(filters),
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam }) => {
      const params: LibraryListQuery = { limit };
      if (typeof pageParam === "string") {
        params.cursor = pageParam;
      }
      if (filters.platform) {
        params.platform = filters.platform;
      }
      if (filters.brand_kit_id) {
        params.brand_kit_id = filters.brand_kit_id;
      }
      if (typeof filters.favorite === "boolean") {
        params.favorite = filters.favorite;
      }
      if (filters.created_from) {
        params.created_from = filters.created_from;
      }
      if (filters.created_to) {
        params.created_to = filters.created_to;
      }
      if (isUsableSearch(filters.q)) {
        params.q = filters.q;
      }

      const res = await apiClient.GET("/api/v1/content", {
        params: { query: params },
      });
      if (res.error || !res.data) {
        throw new Error(res.error?.error.message ?? "Could not load your content library.");
      }
      return res.data;
    },
    refetchInterval: SIGNED_URL_REFRESH_MS,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
  });

  const items = useMemo(
    () => query.data?.pages.flatMap((page) => page.items) ?? [],
    [query.data],
  );

  return {
    items,
    filters,
    setFilters,
    isLoading: query.isLoading,
    // Only a failure with nothing to show is an error page. A failed later page or background
    // refetch keeps the posts already on screen.
    isError: query.isError && !query.data,
    isFetchNextPageError: query.isFetchNextPageError,
    error: query.error,
    refetch: query.refetch,
    hasNextPage: Boolean(query.hasNextPage),
    isFetchingNextPage: query.isFetchingNextPage,
    fetchNextPage: query.fetchNextPage,
  };
}
