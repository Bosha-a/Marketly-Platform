"use client";

import {
  type InfiniteData,
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";
import type { ApiError, components } from "@marketly/api-client";

import { api } from "@/lib/api";
import { previewOf } from "./display";
import { type ContentPage, contentKeys } from "./useLibrary";

export type ContentItemOut = components["schemas"]["ContentItemOut"];
export type ContentPatch = components["schemas"]["ContentPatch"];
type ContentListItem = ContentPage["items"][number];

export interface ContentItemApiClient {
  GET: (
    path: "/api/v1/content/{content_id}",
    init: { params: { path: { content_id: string } } },
  ) => Promise<{ data?: ContentItemOut; error?: ApiError }>;
  PATCH: (
    path: "/api/v1/content/{content_id}",
    init: { params: { path: { content_id: string } }; body: ContentPatch },
  ) => Promise<{ data?: ContentItemOut; error?: ApiError }>;
  DELETE: (
    path: "/api/v1/content/{content_id}",
    init: { params: { path: { content_id: string } } },
  ) => Promise<{ error?: ApiError }>;
}

export class ContentPatchError extends Error {
  fieldError?: string;

  constructor(message: string, fieldError?: string) {
    super(message);
    this.name = "ContentPatchError";
    this.fieldError = fieldError;
  }
}


function updateItemAcrossListCaches(
  queryClient: QueryClient,
  targetId: string,
  updater: (item: ContentListItem) => ContentListItem | null,
) {
  queryClient.setQueriesData<InfiniteData<ContentPage>>(
    { queryKey: contentKeys.lists() },
    (old) => {
      if (!old) {
        return old;
      }
      return {
        ...old,
        pages: old.pages.map((page) => ({
          ...page,
          items: page.items.flatMap((item) => {
            if (item.id !== targetId) {
              return [item];
            }
            const next = updater(item);
            return next ? [next] : [];
          }),
        })),
      };
    },
  );
}

/** Write a server response into the detail cache and every list that shows the item. */
function applyServerItem(queryClient: QueryClient, updated: ContentItemOut) {
  queryClient.setQueryData(contentKeys.detail(updated.id), updated);
  updateItemAcrossListCaches(queryClient, updated.id, (item) => ({
    ...item,
    caption_preview: previewOf(updated.caption),
    is_favorite: updated.is_favorite,
  }));
}

function setFavoriteEverywhere(queryClient: QueryClient, targetId: string, isFavorite: boolean) {
  queryClient.setQueryData<ContentItemOut | null | undefined>(contentKeys.detail(targetId), (old) =>
    old ? { ...old, is_favorite: isFavorite } : old,
  );
  updateItemAcrossListCaches(queryClient, targetId, (item) => ({
    ...item,
    is_favorite: isFavorite,
  }));
}

export interface UseContentItemOptions {
  client?: ContentItemApiClient;
}

export function useContentItem(contentId: string, options: UseContentItemOptions = {}) {
  const apiClient = options.client ?? (api as unknown as ContentItemApiClient);
  const queryClient = useQueryClient();
  const [favoriteErrors, setFavoriteErrors] = useState<Record<string, string>>({});

  // `null` means the item is gone or belongs to someone else; the API never says which
  // (LIB-AC6). It's a result, not an error, so it isn't retried and doesn't show "Retry".
  const query = useQuery<ContentItemOut | null, Error>({
    queryKey: contentKeys.detail(contentId),
    enabled: Boolean(contentId),
    queryFn: async () => {
      const res = await apiClient.GET("/api/v1/content/{content_id}", {
        params: { path: { content_id: contentId } },
      });
      if (res.error?.error.code === "content.not_found") {
        return null;
      }
      if (res.error || !res.data) {
        throw new Error(res.error?.error.message ?? "Could not load content item.");
      }
      return res.data;
    },
  });

  const patchMutation = useMutation<ContentItemOut, ContentPatchError, ContentPatch>({
    mutationFn: async (body) => {
      const res = await apiClient.PATCH("/api/v1/content/{content_id}", {
        params: { path: { content_id: contentId } },
        body,
      });
      if (res.error || !res.data) {
        const fields = res.error?.error.details?.fields as Record<string, string> | undefined;
        const fieldMsg = fields?.caption ?? fields?.request;
        throw new ContentPatchError(res.error?.error.message ?? "Could not update post.", fieldMsg);
      }
      return res.data;
    },
    onSuccess: (updated) => applyServerItem(queryClient, updated),
  });

  const favoriteMutation = useMutation<
    ContentItemOut,
    Error,
    { targetId: string; isFavorite: boolean }
  >({
    mutationFn: async ({ targetId, isFavorite }) => {
      const res = await apiClient.PATCH("/api/v1/content/{content_id}", {
        params: { path: { content_id: targetId } },
        body: { is_favorite: isFavorite },
      });
      if (res.error || !res.data) {
        throw new Error(res.error?.error.message ?? "Could not update favorite.");
      }
      return res.data;
    },
    onMutate: async ({ targetId, isFavorite }) => {
      setFavoriteErrors((prev) => {
        if (!(targetId in prev)) {
          return prev;
        }
        const next = { ...prev };
        delete next[targetId];
        return next;
      });
      // A refetch already in flight would land after the optimistic value and undo it.
      await queryClient.cancelQueries({ queryKey: contentKeys.all });
      setFavoriteEverywhere(queryClient, targetId, isFavorite);
    },
    onError: (err, { targetId, isFavorite }) => {
      // Roll back only this item. Restoring a whole-cache snapshot would also undo other
      // items' favorites or edits that succeeded in the meantime.
      setFavoriteEverywhere(queryClient, targetId, !isFavorite);
      setFavoriteErrors((prev) => ({ ...prev, [targetId]: err.message }));
    },
    onSuccess: (updated) => applyServerItem(queryClient, updated),
  });

  const deleteMutation = useMutation<void, Error, string>({
    mutationFn: async (targetId) => {
      const res = await apiClient.DELETE("/api/v1/content/{content_id}", {
        params: { path: { content_id: targetId } },
      });
      // Already gone (another tab, or a retry after a lost response) is what the user wanted.
      if (res.error && res.error.error.code !== "content.not_found") {
        throw new Error(res.error.error.message ?? "Could not delete post.");
      }
    },
    onSuccess: (_data, targetId) => {
      queryClient.removeQueries({ queryKey: contentKeys.detail(targetId), exact: true });
      updateItemAcrossListCaches(queryClient, targetId, () => null);
    },
  });

  return {
    item: query.data ?? undefined,
    isLoading: query.isLoading,
    isNotFound: query.data === null,
    isError: query.isError,
    error: query.error,
    refetch: query.refetch,
    patchItem: patchMutation.mutateAsync,
    isSaving: patchMutation.isPending,
    patchError: patchMutation.error,
    toggleFavorite: (targetId: string, isFavorite: boolean) =>
      favoriteMutation.mutateAsync({ targetId, isFavorite }),
    favoriteErrors,
    deleteItem: (targetId: string) => deleteMutation.mutateAsync(targetId),
    isDeleting: deleteMutation.isPending,
    deleteError: deleteMutation.error,
    resetDeleteError: deleteMutation.reset,
  };
}
