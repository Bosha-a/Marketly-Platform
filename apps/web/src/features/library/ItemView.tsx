"use client";

import React, { useState } from "react";
import { formatForCopy } from "@/lib/content/formatForCopy";
import { CaptionEditor } from "./CaptionEditor";
import { DeleteContentDialog } from "./DeleteContentDialog";
import { formatLocalDate, PLATFORM_LABELS, previewOf } from "./display";
import {
  type ContentItemApiClient,
  useContentItem,
} from "./useContentItem";

export interface ItemViewProps {
  contentId: string;
  client?: ContentItemApiClient;
  onDeleted?: () => void;
}

export function ItemView({ contentId, client, onDeleted }: ItemViewProps) {
  const {
    item,
    isLoading,
    isNotFound,
    isDeleted,
    isError,
    error,
    refetch,
    patchItem,
    isSaving,
    patchError,
    toggleFavorite,
    favoriteErrors,
    deleteItem,
    isDeleting,
    deleteError,
    resetDeleteError,
  } = useContentItem(contentId, { client });
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);

  if (isLoading) {
    return <p role="status">Loading post…</p>;
  }

  if (isDeleted) {
    return (
      <section aria-label="Post deleted">
        <p role="status">Post deleted.</p>
        <a href="/library">Back to library</a>
      </section>
    );
  }

  if (isNotFound) {
    return (
      <section aria-label="Post not found">
        <p>This post could not be found. It may have been deleted.</p>
        <a href="/library">Back to library</a>
      </section>
    );
  }

  if (isError) {
    return (
      <div role="alert">
        <p>{error?.message ?? "Could not load content item."}</p>
        <button type="button" onClick={() => void refetch()}>
          Retry
        </button>
      </div>
    );
  }

  if (!item) {
    return null;
  }

  const content = item;
  const fieldError = patchError ? (patchError.fieldError ?? patchError.message) : null;
  const favoriteError = favoriteErrors[content.id] ?? null;
  const platformLabel = PLATFORM_LABELS[content.platform];
  const dateLabel = formatLocalDate(content.created_at);

  async function handleCopy() {
    const text = formatForCopy(content.caption, content.hashtags, content.platform);
    try {
      await navigator.clipboard.writeText(text);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
  }

  return (
    <article aria-label={`${platformLabel} post details`}>
      <header>
        <span>{platformLabel}</span>
        <span dir="auto">{content.brand_kit_snapshot.name}</span>
        <time dateTime={content.created_at}>{dateLabel}</time>
      </header>

      {content.image_url ? (
        <div>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={content.image_url}
            alt={`Generated image for this ${platformLabel} post`}
            width={content.image_width ?? undefined}
            height={content.image_height ?? undefined}
          />
          {content.download_url && (
            <p>
              <a href={content.download_url} download>
                Download image
              </a>
            </p>
          )}
        </div>
      ) : (
        <div>Caption only</div>
      )}

      <CaptionEditor
        caption={content.caption}
        originalCaption={content.original_caption}
        platform={content.platform}
        isSaving={isSaving}
        fieldError={fieldError}
        onSave={async (nextCaption) => {
          await patchItem({ caption: nextCaption }).catch(() => undefined);
        }}
        onRevert={async () => {
          await patchItem({ revert_caption: true }).catch(() => undefined);
        }}
      />

      {content.hashtags.length > 0 && (
        <ul dir="auto" aria-label="Hashtags">
          {content.hashtags.map((tag, index) => (
            // Generated hashtags can repeat, so the tag alone isn't a unique key.
            <li key={`${index}-${tag}`}>{tag}</li>
          ))}
        </ul>
      )}

      <div>
        <button type="button" onClick={() => void handleCopy()}>
          {copyState === "copied" ? "Copied" : "Copy"}
        </button>
        <span role="status">
          {copyState === "failed" ? "Copy failed. Select the caption and copy it manually." : ""}
        </span>

        <button
          type="button"
          aria-pressed={content.is_favorite}
          onClick={() => {
            void toggleFavorite(content.id, !content.is_favorite).catch(() => undefined);
          }}
        >
          Favorite
        </button>

        <button
          type="button"
          onClick={() => {
            resetDeleteError();
            setDeleteDialogOpen(true);
          }}
        >
          Delete
        </button>
      </div>

      {favoriteError && <p role="alert">{favoriteError}</p>}

      <DeleteContentDialog
        open={deleteDialogOpen}
        platform={content.platform}
        createdAt={content.created_at}
        captionPreview={previewOf(content.caption)}
        isDeleting={isDeleting}
        errorMessage={deleteError?.message ?? null}
        onCancel={() => setDeleteDialogOpen(false)}
        onConfirm={() => {
          void deleteItem(content.id)
            .then(() => {
              setDeleteDialogOpen(false);
              onDeleted?.();
            })
            .catch(() => undefined);
        }}
      />
    </article>
  );
}
