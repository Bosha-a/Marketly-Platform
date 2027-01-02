"use client";

import React, { useRef, useState } from "react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { ApiRequestError } from "@/lib/errors";
import type { BrandKit, LogoKind } from "./useBrandKits";

export const LOGO_TYPES = "image/png,image/jpeg,image/webp";

const SLOTS: Record<LogoKind, { title: string; hint: string }> = {
  primary: { title: "Primary logo", hint: "Your main logo." },
  light: { title: "Light logo", hint: "A pale version for dark images." },
  icon: { title: "Icon", hint: "A small mark without text." },
};

const FILE_ERRORS: Record<string, string> = {
  "asset.too_large": "This image is too large. Use one up to 5 MB and 4096 by 4096 pixels.",
  "request.too_large": "This image is too large. Use one up to 5 MB and 4096 by 4096 pixels.",
  "asset.unsupported_type": "This file type isn't supported. Use a PNG, JPEG or WebP image.",
  "request.unsupported_media_type":
    "This file type isn't supported. Use a PNG, JPEG or WebP image.",
};

export interface LogoSlotProps {
  kind: LogoKind;
  kitName: string;
  logo: BrandKit["logos"][number] | undefined;
  onUpload: (file: File) => Promise<unknown>;
  onRemove: () => Promise<unknown>;
  onLinkExpired?: () => void;
}

export function LogoSlot({
  kind,
  kitName,
  logo,
  onUpload,
  onRemove,
  onLinkExpired,
}: LogoSlotProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const expiredUrlRef = useRef<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const { title, hint } = SLOTS[kind];
  const fileError = error instanceof ApiRequestError ? FILE_ERRORS[error.code] : undefined;

  async function upload(event: React.ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const file = input.files?.[0];
    if (!file) {
      return;
    }
    setUploading(true);
    setError(null);
    try {
      await onUpload(file);
    } catch (reason) {
      setError(reason);
    } finally {
      // So choosing the same file again still counts as a change.
      input.value = "";
      setUploading(false);
    }
  }

  return (
    <section aria-label={title} className="grid content-start gap-3">
      <div>
        <h3 className="font-semibold">{title}</h3>
        <p className="text-sm text-ink-soft">{hint}</p>
      </div>
      {logo ? (
        <div className="grid grid-cols-2 overflow-hidden rounded border border-line">
          {(["light", "dark"] as const).map((tile) => (
            <div
              key={tile}
              data-tile={tile}
              className={`grid h-28 place-items-center p-3 ${tile === "light" ? "bg-white" : "bg-[#222222]"}`}
            >
              {/* Signed links expire, so next/image's cache can't serve them. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={logo.url}
                alt={`${title} on a ${tile} background`}
                className="max-h-20 max-w-full object-contain"
                onError={() => {
                  // Ask for a new link once per link, so a broken image can't loop.
                  if (expiredUrlRef.current !== logo.url) {
                    expiredUrlRef.current = logo.url;
                    onLinkExpired?.();
                  }
                }}
              />
            </div>
          ))}
        </div>
      ) : (
        <p className="grid h-28 place-items-center rounded border border-dashed border-control text-ink-soft">
          Not added
        </p>
      )}
      <input
        ref={inputRef}
        type="file"
        accept={LOGO_TYPES}
        hidden
        aria-label={`Choose a file for ${title}`}
        onChange={(event) => void upload(event)}
      />
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          aria-label={`${logo ? "Replace" : "Upload"} ${title}`}
          onClick={() => inputRef.current?.click()}
          disabled={uploading}
        >
          {uploading ? "Uploading…" : logo ? "Replace" : "Upload"}
        </button>
        {logo && (
          <button
            type="button"
            className="btn-quiet btn-danger"
            aria-label={`Remove ${title}`}
            onClick={() => setRemoving(true)}
            disabled={uploading}
          >
            Remove
          </button>
        )}
      </div>
      {fileError ? (
        <p role="alert" className="text-sm">
          {fileError}
        </p>
      ) : (
        error !== null && <ErrorNotice error={error} />
      )}
      {removing && (
        <ConfirmDialog
          title={`Remove the ${title.toLowerCase()} from “${kitName}”?`}
          confirmLabel="Remove logo"
          busyLabel="Removing…"
          onConfirm={onRemove}
          onClose={() => setRemoving(false)}
        >
          <p>This deletes the file. Posts you already made keep their images.</p>
        </ConfirmDialog>
      )}
    </section>
  );
}
