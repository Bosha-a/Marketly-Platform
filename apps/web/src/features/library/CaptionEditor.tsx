"use client";

import React, { useEffect, useState } from "react";
import type { Platform } from "./useLibrary";

export interface CaptionEditorProps {
  caption: string;
  originalCaption: string;
  platform: Platform;
  isSaving: boolean;
  fieldError?: string | null;
  onSave: (caption: string) => Promise<void> | void;
  onRevert: () => Promise<void> | void;
  /** Reports whether the text differs from the saved caption. */
  onDirtyChange?: (isDirty: boolean) => void;
}

export function CaptionEditor({
  caption,
  originalCaption,
  platform,
  isSaving,
  fieldError,
  onSave,
  onRevert,
  onDirtyChange,
}: CaptionEditorProps) {
  const [draft, setDraft] = useState(caption);

  useEffect(() => {
    setDraft(caption);
  }, [caption]);

  const isDirty = draft !== caption;
  useEffect(() => {
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);

  const canRevert = caption !== originalCaption;

  return (
    <form
      aria-label={`Edit ${platform} post`}
      className="grid gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void onSave(draft);
      }}
    >
      <div className="grid gap-1">
        <label htmlFor="library-caption-editor">Caption</label>
        <textarea
          id="library-caption-editor"
          dir="auto"
          rows={6}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          disabled={isSaving}
          aria-invalid={Boolean(fieldError)}
          aria-describedby={fieldError ? "library-caption-error" : undefined}
        />
      </div>

      {fieldError && (
        <p id="library-caption-error" role="alert">
          {fieldError}
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={isSaving}>
          {isSaving ? "Saving…" : "Save caption"}
        </button>

        {canRevert && (
          <button
            type="button"
            disabled={isSaving}
            onClick={() => void onRevert()}
          >
            Revert to original
          </button>
        )}
      </div>
    </form>
  );
}
