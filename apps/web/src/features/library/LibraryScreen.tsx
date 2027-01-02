"use client";

import React, { useState } from "react";
import { useBrandKits } from "@/features/brand-kits/useBrandKits";
import { Checklist } from "@/features/onboarding/Checklist";
import { errorText } from "@/lib/errors";
import { DeleteContentDialog } from "./DeleteContentDialog";
import { LibraryFilters } from "./LibraryFilters";
import { LibraryGrid } from "./LibraryGrid";
import { useContentItem } from "./useContentItem";
import { useLibrary, type ContentListItem } from "./useLibrary";

export function LibraryScreen() {
  const library = useLibrary();
  const brandKits = useBrandKits();
  const [pendingDelete, setPendingDelete] = useState<ContentListItem | null>(null);
  // No item is open here; this only provides the favorite and delete actions for the list.
  const actions = useContentItem("");

  return (
    <>
      <h1 className="mb-6">Library</h1>
      {/* When the library itself fails, its own error is enough. */}
      {!library.isError && <Checklist />}
      <LibraryFilters
        filters={library.filters}
        kits={brandKits.data ?? []}
        onChange={library.setFilters}
      />
      <LibraryGrid
        items={library.items}
        isLoading={library.isLoading}
        isError={library.isError}
        errorMessage={library.error ? errorText(library.error) : undefined}
        hasNextPage={library.hasNextPage}
        isFetchingNextPage={library.isFetchingNextPage}
        loadMoreErrorMessage={library.isFetchNextPageError ? errorText(library.error) : null}
        hasActiveFilters={Object.keys(library.filters).length > 0}
        onClearFilters={() => library.setFilters({})}
        onLoadMore={() => void library.fetchNextPage()}
        onRetry={() => void library.refetch()}
        onToggleFavorite={(item) => {
          void actions.toggleFavorite(item.id, !item.is_favorite).catch(() => undefined);
        }}
        onRequestDelete={(item) => {
          actions.resetDeleteError();
          setPendingDelete(item);
        }}
        favoriteErrors={actions.favoriteErrors}
      />
      {pendingDelete && (
        <DeleteContentDialog
          open
          platform={pendingDelete.platform}
          createdAt={pendingDelete.created_at}
          captionPreview={pendingDelete.caption_preview}
          isDeleting={actions.isDeleting}
          errorMessage={actions.deleteError ? errorText(actions.deleteError) : null}
          onCancel={() => setPendingDelete(null)}
          onConfirm={() => {
            void actions
              .deleteItem(pendingDelete.id)
              .then(() => setPendingDelete(null))
              .catch(() => undefined);
          }}
        />
      )}
    </>
  );
}
