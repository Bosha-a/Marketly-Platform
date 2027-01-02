"use client";

import Link from "next/link";
import React from "react";
import { formatLocalDate, PLATFORM_LABELS } from "./display";
import type { ContentListItem } from "./useLibrary";

export interface LibraryCardProps {
  item: ContentListItem;
  onToggleFavorite?: (item: ContentListItem) => void;
  onRequestDelete?: (item: ContentListItem) => void;
  favoriteError?: string | null;
}

export function LibraryCard({
  item,
  onToggleFavorite,
  onRequestDelete,
  favoriteError,
}: LibraryCardProps) {
  const platformLabel = PLATFORM_LABELS[item.platform];
  const dateLabel = formatLocalDate(item.created_at);
  // Every card has Favorite and Delete buttons; name the post so a screen reader's button list
  // tells them apart.
  const postName = `${platformLabel} post from ${dateLabel}`;
  const modelsText = item.image_model
    ? `${item.text_model}, ${item.image_model}`
    : item.text_model;

  return (
    <article aria-label={postName} className="grid content-start gap-2">
      <div className="grid aspect-square grid-cols-[100%] grid-rows-[100%] place-items-center overflow-hidden rounded bg-stage">
        {item.thumbnail_url ? (
          // Signed Storage URLs expire in 10 minutes, so next/image's cache can't serve them.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={item.thumbnail_url}
            alt=""
            loading="lazy"
            decoding="async"
            className="h-full w-full object-contain"
          />
        ) : (
          <div className="text-ink-soft">Caption only</div>
        )}
      </div>

      <div className="flex flex-wrap items-baseline gap-x-3">
        <span className="font-bold">{platformLabel}</span>
        <span dir="auto">{item.brand_kit_name}</span>
        <time dateTime={item.created_at} className="text-sm text-ink-soft">{dateLabel}</time>
      </div>

      <p dir="auto" className="line-clamp-3">
        {item.caption_preview}
      </p>
      <p className="text-sm text-ink-soft">{modelsText}</p>

      <div className="flex flex-wrap items-center gap-1">
        <Link
          href={`/library/${item.id}`}
          aria-label={`Open post: ${postName}`}
          className="mr-auto py-2"
        >
          Open post
        </Link>
        {onToggleFavorite && (
          // A toggle keeps one label; aria-pressed carries the state. Changing the label as well
          // would make screen readers announce "Unfavorite, pressed".
          <button
            type="button"
            className={`btn-quiet px-2 ${item.is_favorite ? "text-link" : "text-ink-soft"}`}
            aria-pressed={item.is_favorite}
            aria-describedby={`favorite-${item.id}`}
            onClick={() => onToggleFavorite(item)}
          >
            <span aria-hidden="true">{item.is_favorite ? "★" : "☆"}</span>
            Favorite
          </button>
        )}
        <span id={`favorite-${item.id}`} hidden>
          {postName}
        </span>
        {onRequestDelete && (
          <button
            type="button"
            className="btn-quiet btn-danger px-2"
            aria-label={`Delete ${postName}`}
            onClick={() => onRequestDelete(item)}
          >
            Delete
          </button>
        )}
      </div>

      {favoriteError && <p role="alert">{favoriteError}</p>}
    </article>
  );
}
