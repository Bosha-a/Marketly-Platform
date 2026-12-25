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
import { type ContentPage, contentKeys, SIGNED_URL_REFRESH_MS } from "./useLibrary";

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

/**
 * Write a saved caption into the detail cache and every list that shows the item. The favorite
 * flag stays as cached: a click made while the caption was saving is newer than this response.
 */
function applySavedCaption(queryClient: QueryClient, updated: ContentItemOut) {
  queryClient.setQueryData<ContentItemOut | null>(contentKeys.detail(updated.id), (old) =>
    old
      ? {
          ...updated,
          is_favorite: old.is_favorite,
          // The API leaves the links out when it can't sign them; the current ones still work.
          image_url: updated.image_url ?? old.image_url,
          download_url: updated.download_url ?? old.download_url,
        }
      : updated,
  );
  updateItemAcrossListCaches(queryClient, updated.id, (item) => ({
    ...item,
    caption_preview: previewOf(updated.caption),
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
  // Mutations that share a scope run one at a time, so the server applies changes in click order.
  const scope = { id: `content-${contentId}` };
  // When the user opens another version, a new key makes React Query start fresh instead of
  // moving a save that is still waiting, or an old error, to the new post.
  const mutationKey = ["content-mutation", contentId];

  // `null` means the item is gone or belongs to someone else; the API never says which
  // (LIB-AC6). It's a result, not an error, so it isn't retried and doesn't show "Retry".
  const query = useQuery<ContentItemOut | null, Error>({
    queryKey: contentKeys.detail(contentId),
    enabled: Boolean(contentId),
    refetchInterval: SIGNED_URL_REFRESH_MS,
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
    mutationKey,
    scope,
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
    onSuccess: async (updated) => {
      // A refetch that started before the save would put the old caption back.
      await queryClient.cancelQueries({ queryKey: contentKeys.detail(updated.id), exact: true });
      applySavedCaption(queryClient, updated);
    },
  });

  const favoriteMutation = useMutation<
    ContentItemOut,
    Error,
    { targetId: string; isFavorite: boolean }
  >({
    mutationKey,
    scope,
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
    // Only the flag: the rest of this response may be older than what is on screen.
    onSuccess: (updated, { targetId }) =>
      setFavoriteEverywhere(queryClient, targetId, updated.is_favorite),
  });

  const deleteMutation = useMutation<void, Error, string>({
    mutationKey,
    mutationFn: async (targetId) => {
      const res = await apiClient.DELETE("/api/v1/content/{content_id}", {
        params: { path: { content_id: targetId } },
      });
      // Already gone (another tab, or a retry after a lost response) is what the user wanted.
      if (res.error && res.error.error.code !== "content.not_found") {
        throw new Error(res.error.error.message ?? "Could not delete post.");
      }
    },
    onSuccess: async (_data, targetId) => {
      // A list request already running may have read the post before the delete. Drop its answer
      // and, only in that case, ask again.
      const listsLoading = queryClient.isFetching({ queryKey: contentKeys.lists() }) > 0;
      await queryClient.cancelQueries({ queryKey: contentKeys.lists() });
      await queryClient.cancelQueries({ queryKey: contentKeys.detail(targetId), exact: true });
      // `null` rather than removing the query: an open detail page would fetch the post again.
      queryClient.setQueryData(contentKeys.detail(targetId), null);
      updateItemAcrossListCaches(queryClient, targetId, () => null);
      if (listsLoading) {
        void queryClient.invalidateQueries({ queryKey: contentKeys.lists() });
      }
    },
  });

  return {
    item: query.data ?? undefined,
    isLoading: query.isLoading,
    isNotFound: query.data === null,
    // The user deleted this post here, as opposed to opening one that is already gone.
    isDeleted:
      query.data === null && deleteMutation.variables === contentId && !deleteMutation.isError,
    // A failed background refetch keeps the post, and any unsaved caption, on screen.
    isError: query.isError && !query.data,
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
