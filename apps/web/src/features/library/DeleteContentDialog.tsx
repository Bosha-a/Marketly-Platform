"use client";

import React, { useEffect, useRef } from "react";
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

/**
 * Native `<dialog>` confirmation for deleting a content item.
 *
 * `showModal()` makes the page behind it inert, traps focus and adds the backdrop. The dialog
 * must not carry the `open` attribute when it mounts: `showModal()` refuses a dialog that is
 * already open (non-modally), which would leave the page behind it clickable.
 */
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
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const cancelButtonRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    const previouslyFocused =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) {
      if (typeof dialog.showModal === "function") {
        dialog.showModal();
      } else {
        // jsdom and very old browsers: fall back to a non-modal open dialog.
        dialog.setAttribute("open", "");
      }
    }
    cancelButtonRef.current?.focus();

    return () => {
      if (dialog && typeof dialog.close === "function" && dialog.open) {
        dialog.close();
      }
      previouslyFocused?.focus();
    };
  }, [open]);

  if (!open) {
    return null;
  }

  const dateLabel = formatLocalDate(createdAt);
  const snippet = previewOf(captionPreview, 80);

  function handleKeyDown(e: React.KeyboardEvent<HTMLDialogElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      if (!isDeleting) {
        onCancel();
      }
      return;
    }
    if (e.key !== "Tab" || !dialogRef.current) {
      return;
    }
    const focusables = Array.from(
      dialogRef.current.querySelectorAll<HTMLElement>(
        'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      ),
    );
    if (focusables.length === 0) {
      return;
    }
    const first = focusables[0]!;
    const last = focusables[focusables.length - 1]!;
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="delete-content-title"
      aria-describedby="delete-content-description"
      onCancel={(e) => {
        e.preventDefault();
        if (!isDeleting) {
          onCancel();
        }
      }}
      onKeyDown={handleKeyDown}
    >
      <h2 id="delete-content-title">Delete {PLATFORM_LABELS[platform]} post?</h2>
      <p>
        Created on <time dateTime={createdAt}>{dateLabel}</time>
      </p>
      <p dir="auto">{snippet}</p>
      <p id="delete-content-description">
        This permanently deletes the post. It can&apos;t be undone.
      </p>

      {errorMessage && <p role="alert">{errorMessage}</p>}

      <div className="mt-6 flex flex-wrap justify-end gap-2">
        <button
          type="button"
          ref={cancelButtonRef}
          onClick={onCancel}
          disabled={isDeleting}
        >
          Cancel
        </button>
        <button type="button" className="btn-danger" onClick={onConfirm} disabled={isDeleting}>
          {isDeleting ? "Deleting…" : "Confirm delete"}
        </button>
      </div>
    </dialog>
  );
}
