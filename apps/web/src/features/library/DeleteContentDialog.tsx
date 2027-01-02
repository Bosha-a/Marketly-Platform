"use client";

import React from "react";
import { Dialog } from "@/components/Dialog";
import { formatLocalDate, PLATFORM_LABELS, previewOf } from "./display";
import type { Platform } from "./useLibrary";

export interface DeleteContentDialogProps {
  open: boolean;
  platform: Platform;
  createdAt: string;
  captionPreview: string;
  isDeleting: boolean;
  errorMessage?: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}

/** Names the post by platform, date and first words before deleting it (FE-R9). */
export function DeleteContentDialog({
  open,
  platform,
  createdAt,
  captionPreview,
  isDeleting,
  errorMessage,
  onCancel,
  onConfirm,
}: DeleteContentDialogProps) {
  if (!open) {
    return null;
  }

  const dateLabel = formatLocalDate(createdAt);
  const snippet = previewOf(captionPreview, 80);

  return (
    <Dialog
      title={`Delete ${PLATFORM_LABELS[platform]} post?`}
      busy={isDeleting}
      onClose={onCancel}
    >
      <p>
        Created on <time dateTime={createdAt}>{dateLabel}</time>
      </p>
      <p dir="auto">{snippet}</p>
      <p>
        This permanently deletes the post. It can&apos;t be undone.
      </p>

      {errorMessage && <p role="alert">{errorMessage}</p>}

      <div className="mt-6 flex flex-wrap justify-end gap-2">
        <button
          type="button"
          data-autofocus
          onClick={onCancel}
          disabled={isDeleting}
        >
          Cancel
        </button>
        <button type="button" className="btn-danger" onClick={onConfirm} disabled={isDeleting}>
          {isDeleting ? "Deleting…" : "Confirm delete"}
        </button>
      </div>
    </Dialog>
  );
}
