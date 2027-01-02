"use client";

import Link from "next/link";
import React, { useEffect, useRef, useState } from "react";
import type { components } from "@marketly/api-client";
import { errorText } from "@/lib/errors";

import { LogoOverlayPicker } from "@/features/generate/LogoOverlayPicker";
import { ModelPicker } from "@/features/generate/ModelPicker";
import { ProgressPanel } from "@/features/generate/ProgressPanel";
import { PROVIDER_LABELS } from "@/features/generate/nextSteps";
import { type RegenerateApiClient, useRegenerate } from "./useRegenerate";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type CredentialStatus = components["schemas"]["CredentialStatus"];
type LogoOverlay = components["schemas"]["LogoOverlay"];
type ModelsOut = components["schemas"]["ModelsOut"];
type Provider = components["schemas"]["Provider"];
type RegenerateScope = components["schemas"]["RegenerateRequest"]["scope"];
type RegenerationDefaults = components["schemas"]["RegenerationDefaults"];

const SCOPE_OPTIONS: { value: RegenerateScope; label: string }[] = [
  { value: "caption", label: "Caption" },
  { value: "image", label: "Image" },
  { value: "both", label: "Caption and image" },
];

const SCOPE_LABELS: Record<RegenerateScope, string> = {
  caption: "Caption",
  image: "Image",
  both: "Caption and image",
};

export interface RegenerateDialogProps {
  open: boolean;
  contentId: string;
  defaults: RegenerationDefaults;
  brandKits: BrandKitOut[];
  models: ModelsOut;
  credentials: CredentialStatus[];
  initialScope?: RegenerateScope;
  lockedRetry?: boolean;
  isLoadingSetup?: boolean;
  setupError?: string | null;
  client?: RegenerateApiClient;
  onCancel: () => void;
  onSuccess: (newContentId: string, status: "succeeded" | "partially_succeeded") => void;
}

export function RegenerateDialog({
  open,
  contentId,
  defaults,
  brandKits,
  models,
  credentials,
  initialScope,
  lockedRetry = false,
  isLoadingSetup = false,
  setupError = null,
  client,
  onCancel,
  onSuccess,
}: RegenerateDialogProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const defaultScope: RegenerateScope =
    initialScope ?? (defaults.image_model ? "both" : "caption");

  const [scope, setScope] = useState<RegenerateScope>(defaultScope);
  const [brandKitId, setBrandKitId] = useState<string>(defaults.brand_kit_id ?? "");
  const [provider, setProvider] = useState<Provider | "">(defaults.provider);
  const [textModel, setTextModel] = useState<string>(defaults.text_model);
  const [imageModel, setImageModel] = useState<string>(defaults.image_model ?? "");
  const [logoOverlay, setLogoOverlay] = useState<LogoOverlay | null>(
    defaults.logo_overlay ?? null,
  );

  const {
    submit,
    reset,
    isSubmitting,
    submitError,
    generationId,
    generation,
    newContentId,
    isPolling,
    pollError,
    timedOut,
    cancel,
    isCanceling,
    cancelError,
  } = useRegenerate(contentId, { client, onSucceeded: onSuccess });

  useEffect(() => {
    if (!open) {
      return;
    }
    const nextScope: RegenerateScope =
      initialScope ?? (defaults.image_model ? "both" : "caption");
    setScope(nextScope);
    setBrandKitId(defaults.brand_kit_id ?? "");
    setProvider(defaults.provider);
    setTextModel(defaults.text_model);
    setImageModel(defaults.image_model ?? "");
    setLogoOverlay(nextScope === "caption" ? null : (defaults.logo_overlay ?? null));
    reset();

    const previouslyFocused =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) {
      if (typeof dialog.showModal === "function") {
        dialog.showModal();
      } else {
        dialog.setAttribute("open", "");
      }
    }

    return () => {
      if (dialog && typeof dialog.close === "function" && dialog.open) {
        dialog.close();
      }
      previouslyFocused?.focus();
    };
    // Reset only when opening/closing the dialog or targeting another item.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, contentId, initialScope, lockedRetry]);

  if (!open) {
    return null;
  }

  const effectiveScope: RegenerateScope = lockedRetry ? "image" : scope;
  const output: "caption" | "caption_and_image" =
    effectiveScope === "caption" ? "caption" : "caption_and_image";
  const selectedKit = brandKits.find((kit) => kit.id === brandKitId) ?? null;
  // The kit may have lost the original logo since. Checked on every render, because the kits can
  // load after the dialog opens.
  const overlayLogoGone =
    logoOverlay !== null &&
    selectedKit !== null &&
    !selectedKit.logos.some((logo) => logo.kind === logoOverlay.logo);
  const effectiveOverlay = overlayLogoGone ? null : logoOverlay;

  const providerValid = Boolean(
    provider && credentials.some((c) => c.provider === provider && c.status === "valid"),
  );
  const textModels = provider ? (models.providers[provider]?.text ?? []) : [];
  const imageModels = provider ? (models.providers[provider]?.image ?? []) : [];
  const textModelEnabled = Boolean(
    provider && textModel && textModels.some((m) => m.id === textModel),
  );
  const imageModelEnabled =
    output === "caption" ||
    Boolean(provider && imageModel && imageModels.some((m) => m.id === imageModel));

  const missingKit = !brandKitId;
  const canSubmit =
    !isLoadingSetup &&
    !setupError &&
    !missingKit &&
    providerValid &&
    textModelEnabled &&
    imageModelEnabled &&
    !isSubmitting;

  const inProgress = Boolean(generationId);
  const confirmLabel = lockedRetry ? "Confirm retry image" : "Confirm regenerate";

  function handleScopeChange(nextScope: RegenerateScope) {
    setScope(nextScope);
    if (nextScope === "caption") {
      setLogoOverlay(null);
    }
  }

  function handleBrandKitChange(nextKitId: string) {
    setBrandKitId(nextKitId);
    setLogoOverlay(null);
  }

  function handleProviderChange(nextProvider: Provider | "") {
    setProvider(nextProvider);
    setTextModel("");
    setImageModel("");
  }

  function handleConfirm() {
    if (!canSubmit || !provider) {
      return;
    }
    void submit({
      scope: effectiveScope,
      brand_kit_id: brandKitId,
      provider,
      text_model: textModel,
      image_model: effectiveScope === "caption" ? null : imageModel,
      logo_overlay: effectiveScope === "caption" ? null : effectiveOverlay,
    });
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLDialogElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      if (!isSubmitting) {
        onCancel();
      }
    }
  }

  const fieldErrors =
    submitError?.details && typeof submitError.details.fields === "object"
      ? (submitError.details.fields as Record<string, string>)
      : undefined;

  const overlayError =
    submitError?.code === "brand_kit.logo_missing"
      ? { code: submitError.code, message: submitError.message }
      : null;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="regenerate-dialog-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!isSubmitting) {
          onCancel();
        }
      }}
      onKeyDown={handleKeyDown}
    >
      <h2 id="regenerate-dialog-title" className="mb-4">
        {lockedRetry ? "Retry image" : "Regenerate post"}
      </h2>

      {isLoadingSetup && <p role="status">Loading regeneration options…</p>}
      {setupError && <p role="alert">{setupError}</p>}

      {!isLoadingSetup && !setupError && !inProgress && (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
          {lockedRetry ? (
            <section aria-label="Retry summary">
              <p>
                Only the image step will run. Your caption will be kept in a new version.
              </p>
              <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 text-sm">
                <dt>Brand Kit</dt>
                <dd>{selectedKit?.name ?? defaults.brand_kit_name}</dd>
                <dt>Provider</dt>
                <dd>{provider ? PROVIDER_LABELS[provider] : ""}</dd>
                <dt>Image model</dt>
                <dd>{imageModel}</dd>
                {effectiveOverlay && (
                  <>
                    <dt>Logo overlay</dt>
                    <dd>
                      {effectiveOverlay.logo} ({effectiveOverlay.position})
                    </dd>
                  </>
                )}
              </dl>
            </section>
          ) : (
            <>
              <fieldset className="grid gap-2">
                <legend className="mb-2">What to regenerate</legend>
                {SCOPE_OPTIONS.map((option) => (
                  <label key={option.value} className="flex items-center gap-3 font-normal">
                    <input
                      type="radio"
                      name="regenerate-scope"
                      value={option.value}
                      checked={scope === option.value}
                      onChange={() => handleScopeChange(option.value)}
                    />
                    {option.label}
                  </label>
                ))}
              </fieldset>

              <div className="grid gap-1">
                <label htmlFor="regenerate-brand-kit">Brand Kit</label>
                <select
                  id="regenerate-brand-kit"
                  required
                  value={brandKitId}
                  onChange={(e) => handleBrandKitChange(e.target.value)}
                >
                  <option value="">Choose a Brand Kit</option>
                  {brandKits.map((kit) => (
                    <option key={kit.id} value={kit.id}>
                      {kit.name}
                    </option>
                  ))}
                </select>
                {defaults.brand_kit_id === null && (
                  <p role="alert">The original Brand Kit was deleted. Choose one.</p>
                )}
              </div>

              <ModelPicker
                models={models}
                credentials={credentials}
                provider={provider}
                textModel={textModel}
                imageModel={imageModel}
                output={output}
                onProviderChange={handleProviderChange}
                onTextModelChange={setTextModel}
                onImageModelChange={setImageModel}
                fieldErrors={fieldErrors}
              />

              {provider && !providerValid && (
                <p role="alert">
                  No valid API key is saved for {PROVIDER_LABELS[provider]}.{" "}
                  <Link href="/settings/api-keys">Settings → API keys</Link>
                </p>
              )}
              {provider && textModel && !textModelEnabled && (
                <p role="alert">
                  The previously selected text model is unavailable. Choose an enabled model.
                </p>
              )}
              {provider && output === "caption_and_image" && imageModel && !imageModelEnabled && (
                <p role="alert">
                  The previously selected image model is unavailable. Choose an enabled model.
                </p>
              )}

              <LogoOverlayPicker
                brandKit={selectedKit}
                output={output}
                value={effectiveOverlay}
                onChange={setLogoOverlay}
                error={overlayError}
              />
              {overlayLogoGone && output === "caption_and_image" && (
                <p role="status">
                  The original logo is no longer in this Brand Kit, so no logo will be added.
                </p>
              )}

              <section aria-label="Confirmation summary">
                <h3 className="font-bold">Summary</h3>
                <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 text-sm">
                  <dt>Scope</dt>
                  <dd>{SCOPE_LABELS[effectiveScope]}</dd>
                  <dt>Brand Kit</dt>
                  <dd>{selectedKit?.name ?? "None selected"}</dd>
                  <dt>Provider</dt>
                  <dd>{provider ? PROVIDER_LABELS[provider] : "None selected"}</dd>
                  <dt>Text model</dt>
                  <dd>{textModel || "None selected"}</dd>
                  {effectiveScope !== "caption" && (
                    <>
                      <dt>Image model</dt>
                      <dd>{imageModel || "None selected"}</dd>
                      <dt>Logo overlay</dt>
                      <dd>
                        {effectiveOverlay
                          ? `${effectiveOverlay.logo} (${effectiveOverlay.position})`
                          : "None"}
                      </dd>
                    </>
                  )}
                </dl>
              </section>
            </>
          )}

          {submitError && (
            <div role="alert">
              <p>{submitError.message}</p>
              {submitError.request_id && (
                <p className="select-all text-sm">Reference: {submitError.request_id}</p>
              )}
            </div>
          )}

          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" onClick={onCancel} disabled={isSubmitting}>
              Cancel
            </button>
            <button type="button" className="btn-main" onClick={handleConfirm} disabled={!canSubmit}>
              {isSubmitting ? "Starting…" : confirmLabel}
            </button>
          </div>
        </div>
      )}

      {inProgress && (
        <div className="grid gap-4">
          {isPolling && !generation && <p role="status">Starting…</p>}
          {pollError && <p role="alert">{errorText(pollError)}</p>}
          {generation && (
            <ProgressPanel
              generation={generation}
              timedOut={timedOut}
              isCanceling={isCanceling}
              cancelError={cancelError ? errorText(cancelError) : null}
              onCancel={cancel}
            />
          )}
          {newContentId && (
            <p>
              <Link href={`/library/${newContentId}`}>View new version</Link>
            </p>
          )}
          <div>
            <button type="button" onClick={onCancel}>
              Close
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
}
