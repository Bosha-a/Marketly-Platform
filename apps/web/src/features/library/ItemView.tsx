"use client";

import Link from "next/link";
import React, { useEffect, useState } from "react";
import type { components } from "@marketly/api-client";
import { errorText } from "@/lib/errors";
import { formatForCopy } from "@/lib/content/formatForCopy";
import { CaptionEditor } from "./CaptionEditor";
import { DeleteContentDialog } from "./DeleteContentDialog";
import { formatLocalDate, PLATFORM_LABELS, previewOf } from "./display";
import { RegenerateDialog } from "./RegenerateDialog";
import {
  type ContentItemApiClient,
  useContentItem,
} from "./useContentItem";
import type { RegenerateApiClient } from "./useRegenerate";
import { VersionList } from "./VersionList";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type CredentialStatus = components["schemas"]["CredentialStatus"];
type ModelsOut = components["schemas"]["ModelsOut"];

const EMPTY_MODELS: ModelsOut = { providers: {} };

export interface ItemViewProps {
  contentId: string;
  client?: ContentItemApiClient;
  regenerateClient?: RegenerateApiClient;
  brandKits?: BrandKitOut[];
  models?: ModelsOut;
  credentials?: CredentialStatus[];
  isLoadingSetup?: boolean;
  setupError?: string | null;
  onDeleted?: () => void;
  onSelectVersion?: (contentId: string) => void;
}

export function ItemView({
  contentId,
  client,
  regenerateClient,
  brandKits = [],
  models = EMPTY_MODELS,
  credentials = [],
  isLoadingSetup = false,
  setupError = null,
  onDeleted,
  onSelectVersion,
}: ItemViewProps) {
  const [activeContentId, setActiveContentId] = useState(contentId);
  useEffect(() => {
    setActiveContentId(contentId);
  }, [contentId]);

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
  } = useContentItem(activeContentId, { client });
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [regenOpen, setRegenOpen] = useState(false);
  const [regenInitialScope, setRegenInitialScope] = useState<
    "caption" | "image" | "both" | undefined
  >(undefined);
  const [regenLockedRetry, setRegenLockedRetry] = useState(false);
  const [readyVersionId, setReadyVersionId] = useState<string | null>(null);
  const [captionDirty, setCaptionDirty] = useState(false);

  if (isLoading) {
    return <p role="status">Loading post…</p>;
  }

  if (isDeleted) {
    return (
      <section aria-label="Post deleted">
        <p role="status">Post deleted.</p>
        <Link href="/library">Back to library</Link>
      </section>
    );
  }

  if (isNotFound) {
    return (
      <section aria-label="Post not found">
        <p>This post could not be found. It may have been deleted.</p>
        <Link href="/library">Back to library</Link>
      </section>
    );
  }

  if (isError) {
    return (
      <div role="alert" className="grid justify-items-start gap-3 rounded-lg bg-error-bg p-4">
        <p>{errorText(error)}</p>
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

  const regen = content.regeneration;
  const sourceKit = regen.brand_kit_id
    ? (brandKits.find((kit) => kit.id === regen.brand_kit_id) ?? null)
    : null;
  const providerValid = credentials.some(
    (cred) => cred.provider === regen.provider && cred.status === "valid",
  );
  // The server checks the text model too (scope=image still sends it), so a disabled one
  // must route to the full dialog where it can be changed.
  const textModelEnabled = (models.providers[regen.provider]?.text ?? []).some(
    (model) => model.id === regen.text_model,
  );
  const imageModelEnabled = Boolean(
    regen.image_model &&
      (models.providers[regen.provider]?.image ?? []).some(
        (model) => model.id === regen.image_model,
      ),
  );
  const overlayAvailable =
    !regen.logo_overlay ||
    Boolean(sourceKit?.logos.some((logo) => logo.kind === regen.logo_overlay?.logo));
  const canQuickRetry =
    sourceKit !== null &&
    providerValid &&
    textModelEnabled &&
    imageModelEnabled &&
    overlayAvailable;

  function handleSelectVersion(nextId: string) {
    setCopyState("idle");
    setDeleteDialogOpen(false);
    setRegenOpen(false);
    setReadyVersionId(null);
    if (onSelectVersion) {
      onSelectVersion(nextId);
    } else {
      setActiveContentId(nextId);
    }
  }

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
    <article aria-label={`${platformLabel} post details`} className="grid max-w-2xl gap-6">
      <header className="flex flex-wrap items-baseline gap-x-3">
        <span className="font-bold">{platformLabel}</span>
        <span dir="auto">{content.brand_kit_snapshot.name}</span>
        <time dateTime={content.created_at} className="text-sm text-ink-soft">{dateLabel}</time>
      </header>

      {content.image_url ? (
        <div>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            className="h-auto max-h-[40rem] w-auto max-w-full rounded bg-stage"
            src={content.image_url}
            alt={`Generated image for this ${platformLabel} post`}
            width={content.image_width ?? undefined}
            height={content.image_height ?? undefined}
          />
          {content.download_url && (
            <p className="mt-2">
              <a href={content.download_url} download>
                Download image
              </a>
            </p>
          )}
        </div>
      ) : (
        <p className="text-ink-soft">Caption only</p>
      )}

      <CaptionEditor
        key={content.id}
        onDirtyChange={setCaptionDirty}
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
        <ul aria-label="Hashtags" className="flex flex-wrap gap-x-3 text-link">
          {content.hashtags.map((tag, index) => (
            // Generated hashtags can repeat, so the tag alone isn't a unique key.
            <li key={`${index}-${tag}`} dir="auto">
              {tag}
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-2">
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
            setRegenInitialScope(undefined);
            setRegenLockedRetry(false);
            setRegenOpen(true);
          }}
        >
          Regenerate
        </button>

        {regen.image_retry_available && (
          <button
            type="button"
            onClick={() => {
              setRegenInitialScope("image");
              setRegenLockedRetry(canQuickRetry);
              setRegenOpen(true);
            }}
          >
            Retry image
          </button>
        )}

        <button
          type="button"
          className="btn-quiet btn-danger"
          onClick={() => {
            resetDeleteError();
            setDeleteDialogOpen(true);
          }}
        >
          Delete
        </button>
      </div>

      {favoriteError && <p role="alert">{favoriteError}</p>}

      {readyVersionId && readyVersionId !== content.id && (
        <p role="status">
          Your new version is ready.{" "}
          <button type="button" onClick={() => handleSelectVersion(readyVersionId)}>
            Open new version
          </button>
        </p>
      )}

      <VersionList
        versions={content.versions}
        currentId={content.id}
        onSelectVersion={handleSelectVersion}
      />

      <RegenerateDialog
        open={regenOpen}
        contentId={content.id}
        defaults={regen}
        brandKits={brandKits}
        models={models}
        credentials={credentials}
        initialScope={regenInitialScope}
        lockedRetry={regenLockedRetry}
        isLoadingSetup={isLoadingSetup}
        setupError={setupError}
        client={regenerateClient}
        onCancel={() => setRegenOpen(false)}
        onSuccess={(newId, status) => {
          // Open the new version only if the user is waiting for it, would lose no unsaved
          // caption, and has no image error to read first.
          if (regenOpen && !captionDirty && status === "succeeded") {
            handleSelectVersion(newId);
          } else {
            setReadyVersionId(newId);
          }
        }}
      />

      <DeleteContentDialog
        open={deleteDialogOpen}
        platform={content.platform}
        createdAt={content.created_at}
        captionPreview={previewOf(content.caption)}
        isDeleting={isDeleting}
        errorMessage={deleteError ? errorText(deleteError) : null}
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
