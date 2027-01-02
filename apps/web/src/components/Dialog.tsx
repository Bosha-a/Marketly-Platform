"use client";

import React, { useEffect, useId, useRef, type ReactNode } from "react";

export interface DialogProps {
  title: ReactNode;
  /** While true, Escape doesn't close the dialog. */
  busy?: boolean;
  onClose: () => void;
  children: ReactNode;
}

/**
 * A native modal dialog. Mount it to open it, unmount it to close it. `showModal()` makes the page
 * behind it inert and keeps focus inside; focus returns to the opener on close. Mark the element
 * that should get focus first with `data-autofocus`.
 */
export function Dialog({ title, busy = false, onClose, children }: DialogProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) {
      if (typeof dialog.showModal === "function") {
        dialog.showModal();
      } else {
        // jsdom has no modal dialogs.
        dialog.setAttribute("open", "");
      }
    }
    dialog?.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    return () => {
      if (dialog?.open && typeof dialog.close === "function") {
        dialog.close();
      }
      opener?.focus();
    };
  }, []);

  function requestClose(event: React.SyntheticEvent) {
    event.preventDefault();
    if (!busy) {
      onClose();
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={requestClose}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          requestClose(event);
        }
      }}
    >
      <h2 id={titleId} className="mb-3">
        {title}
      </h2>
      {children}
    </dialog>
  );
}
