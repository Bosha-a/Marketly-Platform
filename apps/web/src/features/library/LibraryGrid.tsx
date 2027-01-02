"use client";

import Link from "next/link";
import React, { useEffect, useRef } from "react";
import { LibraryCard } from "./LibraryCard";
import type { ContentListItem } from "./useLibrary";

export interface LibraryGridProps {
  items: ContentListItem[];
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  /** A later page failed; the posts already shown stay. */
  loadMoreErrorMessage?: string | null;
  /** True when any filter or search is applied, so "no results" isn't "no posts yet". */
  hasActiveFilters?: boolean;
  onClearFilters?: () => void;
  onLoadMore: () => void;
  onRetry: () => void;
  onToggleFavorite?: (item: ContentListItem) => void;
  onRequestDelete?: (item: ContentListItem) => void;
  favoriteErrors?: Record<string, string>;
}

export function LibraryGrid({
  items,
  isLoading,
  isError,
  errorMessage,
  hasNextPage,
  isFetchingNextPage,
  loadMoreErrorMessage,
  hasActiveFilters = false,
  onClearFilters,
  onLoadMore,
  onRetry,
  onToggleFavorite,
  onRequestDelete,
  favoriteErrors,
}: LibraryGridProps) {
  const sentinelRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    // After a failed page, wait for the user to press "Load more" instead of retrying in a loop
    // while the sentinel stays in view.
    if (
      !hasNextPage ||
      isFetchingNextPage ||
      loadMoreErrorMessage ||
      typeof IntersectionObserver === "undefined"
    ) {
      return;
    }
    const target = sentinelRef.current;
    if (!target) {
      return;
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        onLoadMore();
      }
    });
    observer.observe(target);
    return () => observer.disconnect();
  }, [hasNextPage, isFetchingNextPage, loadMoreErrorMessage, onLoadMore]);

  if (isLoading) {
    return <p role="status">Loading library…</p>;
  }

  if (isError) {
    return (
      <div role="alert" className="grid justify-items-start gap-3 rounded-lg bg-error-bg p-4">
        <p>{errorMessage ?? "Could not load your content library."}</p>
        <button type="button" onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }

  // Deleting every loaded post can leave more pages; then the list below still offers "Load more".
  const isEmpty = items.length === 0 && !hasNextPage;

  if (isEmpty && hasActiveFilters) {
    return (
      <section aria-label="No matching posts" className="grid justify-items-start gap-4">
        <p>No posts match these filters.</p>
        {onClearFilters && (
          <button type="button" onClick={onClearFilters}>
            Clear filters
          </button>
        )}
      </section>
    );
  }

  if (isEmpty) {
    return (
      <section aria-label="Empty library" className="grid justify-items-start gap-4">
        <p>You don&apos;t have any saved posts yet.</p>
        <Link href="/generate" className="btn-main">
          Generate your first post
        </Link>
      </section>
    );
  }

  return (
    <section aria-label="Content library" className="grid justify-items-start gap-8">
      <div className="grid w-full gap-x-6 gap-y-10 sm:grid-cols-2 xl:grid-cols-3">
        {items.map((item) => (
          <LibraryCard
            key={item.id}
            item={item}
            onToggleFavorite={onToggleFavorite}
            onRequestDelete={onRequestDelete}
            favoriteError={favoriteErrors?.[item.id] ?? null}
          />
        ))}
      </div>

      <div ref={sentinelRef} aria-hidden="true" />

      {loadMoreErrorMessage && <p role="alert">{loadMoreErrorMessage}</p>}

      {hasNextPage && (
        <button type="button" onClick={onLoadMore} disabled={isFetchingNextPage}>
          {isFetchingNextPage ? "Loading more…" : loadMoreErrorMessage ? "Try again" : "Load more"}
        </button>
      )}
    </section>
  );
}
