"use client";

import React from "react";
import { formatLocalDate, PLATFORM_LABELS } from "./display";
import type { ContentListItem, Platform } from "./useLibrary";

const PLATFORM_ASPECT_RATIOS: Record<Platform, string> = {
  facebook: "1 / 1",
  instagram: "4 / 5",
  linkedin: "1.91 / 1",
};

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
  const aspectRatio = PLATFORM_ASPECT_RATIOS[item.platform];
  const platformLabel = PLATFORM_LABELS[item.platform];
  const dateLabel = formatLocalDate(item.created_at);
  // Every card has Favorite and Delete buttons; name the post so a screen reader's button list
  // tells them apart.
  const postName = `${platformLabel} post from ${dateLabel}`;
  const modelsText = item.image_model
    ? `${item.text_model} · ${item.image_model}`
    : item.text_model;

  return (
    <article aria-label={postName}>
      <div style={{ aspectRatio, overflow: "hidden" }}>
        {item.thumbnail_url ? (
          // Signed Storage URLs expire in 10 minutes, so next/image's cache can't serve them.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={item.thumbnail_url}
            alt=""
            loading="lazy"
            decoding="async"
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        ) : (
          <div>Caption only</div>
        )}
      </div>

      <div>
        <span>{platformLabel}</span>
        <span dir="auto">{item.brand_kit_name}</span>
        <time dateTime={item.created_at}>{dateLabel}</time>
      </div>

      <p dir="auto">{item.caption_preview}</p>
      <p>{modelsText}</p>

      <div>
        <a href={`/library/${item.id}`} aria-label={`Open ${postName}`}>
          Open post
        </a>
        {onToggleFavorite && (
          // A toggle keeps one label; aria-pressed carries the state. Changing the label as well
          // would make screen readers announce "Unfavorite, pressed".
          <button
            type="button"
            aria-pressed={item.is_favorite}
            aria-describedby={`favorite-${item.id}`}
            onClick={() => onToggleFavorite(item)}
          >
            Favorite
          </button>
        )}
        <span id={`favorite-${item.id}`} hidden>
          {postName}
        </span>
        {onRequestDelete && (
          <button
            type="button"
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
