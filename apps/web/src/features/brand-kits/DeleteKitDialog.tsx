"use client";

import React from "react";
import { ConfirmDialog } from "@/components/ConfirmDialog";

export function DeleteKitDialog({
  name,
  onConfirm,
  onClose,
}: {
  name: string;
  onConfirm: () => Promise<unknown>;
  onClose: () => void;
}) {
  return (
    <ConfirmDialog
      title={`Delete “${name}”?`}
      confirmLabel="Delete Brand Kit"
      busyLabel="Deleting…"
      onConfirm={onConfirm}
      onClose={onClose}
    >
      <p>
        This deletes the Brand Kit and its logos. It can&apos;t be undone. Posts you already made
        keep its name and colors.
      </p>
    </ConfirmDialog>
  );
}
