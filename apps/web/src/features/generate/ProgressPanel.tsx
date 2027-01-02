"use client";

import Link from "next/link";
import React, { useEffect, useRef } from "react";
import type { components } from "@marketly/api-client";

import { getNextStep } from "./nextSteps";

type GenerationOut = components["schemas"]["GenerationOut"];

export function getAnnouncementText(
  generation: GenerationOut,
  timedOut: boolean,
): string {
  if (timedOut) {
    return "This generation is taking longer than expected. Check your library in a moment.";
  }

  switch (generation.status) {
    case "queued":
      return "Starting…";
    case "running":
      switch (generation.stage) {
        case "caption":
          return "Writing caption…";
        case "image":
          return "Creating image…";
        case "saving":
          return "Saving…";
        default:
          return "Working…";
      }
    case "succeeded":
      return "Done";
    case "partially_succeeded":
      return "Caption saved. The image failed.";
    case "failed":
      return generation.error?.message ?? "Generation failed.";
    case "canceled":
      return "Canceled";
  }
}

function statusTone(generation: GenerationOut, timedOut: boolean): string {
  if (timedOut || generation.status === "partially_succeeded") {
    return "bg-warning-bg text-warning";
  }
  switch (generation.status) {
    case "succeeded":
      return "bg-success-bg text-success";
    case "failed":
      return "bg-error-bg text-error";
    case "canceled":
      return "bg-stage text-ink";
    default:
      return "bg-info-bg text-info";
  }
}

export interface ProgressPanelProps {
  generation: GenerationOut;
  timedOut?: boolean;
  isCanceling?: boolean;
  cancelError?: string | null;
  onCancel?: () => void;
  alternativeProvider?: {
    provider: components["schemas"]["Provider"];
    label: string;
    onOpenSwitch: () => void;
  } | null;
}

export function ProgressPanel({
  generation,
  timedOut = false,
  isCanceling = false,
  cancelError = null,
  onCancel,
  alternativeProvider = null,
}: ProgressPanelProps) {
  const errorHeadingRef = useRef<HTMLHeadingElement | null>(null);
  const lastFocusedErrorIdRef = useRef<string | null>(null);

  const isFailed = generation.status === "failed";
  const isPartial = generation.status === "partially_succeeded";
  const isActive =
    !timedOut && (generation.status === "queued" || generation.status === "running");

  useEffect(() => {
    if (!isFailed) {
      return;
    }
    const key = `${generation.id}:${generation.error?.code ?? "failed"}`;
    if (lastFocusedErrorIdRef.current !== key) {
      lastFocusedErrorIdRef.current = key;
      errorHeadingRef.current?.focus();
    }
  }, [generation.error?.code, generation.id, isFailed]);

  const announcement = getAnnouncementText(generation, timedOut);
  const nextStep =
    generation.error && (isFailed || isPartial)
      ? getNextStep(generation.error.code, generation.provider, generation.error.details)
      : null;

  return (
    <section aria-label="Generation progress" className="grid justify-items-start gap-3">
      {isFailed && (
        <h2 ref={errorHeadingRef} tabIndex={-1}>
          Generation failed
        </h2>
      )}

      <p
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className={`rounded-full px-3 py-1 text-sm font-semibold ${statusTone(generation, timedOut)}`}
      >
        {announcement}
      </p>

      {isActive && onCancel && (
        <div className="grid justify-items-start gap-2">
          <button type="button" onClick={onCancel} disabled={isCanceling}>
            {isCanceling ? "Canceling…" : "Cancel generation"}
          </button>
          <p className="text-sm text-ink-soft">Canceling stops further steps, though an in-flight provider call may still be billed.</p>
          {cancelError && <p role="alert">{cancelError}</p>}
        </div>
      )}

      {timedOut && !isFailed && !isPartial && generation.status !== "succeeded" && (
        <p>
          <Link href="/library">Open library</Link>
        </p>
      )}

      {nextStep && (
        <div className="grid justify-items-start gap-3">
          <p>{nextStep.instruction}</p>
          {nextStep.href && nextStep.linkLabel && (
            <p>
              {nextStep.external ? (
                <a href={nextStep.href} target="_blank" rel="noreferrer">
                  {nextStep.linkLabel}
                </a>
              ) : (
                <Link href={nextStep.href}>{nextStep.linkLabel}</Link>
              )}
            </p>
          )}
          {nextStep.canOfferSwitch && alternativeProvider && (
            <button type="button" onClick={alternativeProvider.onOpenSwitch}>
              Try with {alternativeProvider.label}
            </button>
          )}
        </div>
      )}
    </section>
  );
}
