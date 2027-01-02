"use client";

import React, { useRef, useState, type ReactNode } from "react";
import { Dialog } from "./Dialog";
import { ErrorNotice } from "./ErrorNotice";

export interface ConfirmDialogProps {
  /** Names the item, for example `Delete “Acme”?` (FR-009). */
  title: string;
  children: ReactNode;
  confirmLabel: string;
  busyLabel: string;
  onConfirm: () => Promise<unknown>;
  onClose: () => void;
}

/** Asks before a destructive action. Closes after it succeeds; shows a failure inside. */
export function ConfirmDialog({
  title,
  children,
  confirmLabel,
  busyLabel,
  onConfirm,
  onClose,
}: ConfirmDialogProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const runningRef = useRef(false);

  async function confirm() {
    if (runningRef.current) {
      return;
    }
    runningRef.current = true;
    setBusy(true);
    setError(null);
    try {
      await onConfirm();
    } catch (reason) {
      setError(reason);
      setBusy(false);
      runningRef.current = false;
      return;
    }
    onClose();
  }

  return (
    <Dialog title={title} busy={busy} onClose={onClose}>
      <div className="grid gap-4">
        <div>{children}</div>
        {error !== null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" data-autofocus onClick={onClose} disabled={busy}>
            Cancel
          </button>
          <button
            type="button"
            className="btn-danger"
            onClick={() => void confirm()}
            disabled={busy}
          >
            {busy ? busyLabel : confirmLabel}
          </button>
        </div>
      </div>
    </Dialog>
  );
}
