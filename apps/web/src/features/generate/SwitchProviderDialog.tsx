"use client";

import React, { useMemo, useState } from "react";
import type { components } from "@marketly/api-client";

import { Dialog } from "@/components/Dialog";
import { getProviderModels, getValidProviders } from "./ModelPicker";
import { PROVIDER_LABELS } from "./nextSteps";

type CredentialStatus = components["schemas"]["CredentialStatus"];
type ModelsOut = components["schemas"]["ModelsOut"];
type Provider = components["schemas"]["Provider"];

export interface SwitchSelection {
  provider: Provider;
  text_model: string;
  image_model: string | null;
}

export interface SwitchProviderDialogProps {
  open: boolean;
  currentProvider: Provider;
  output: "caption" | "caption_and_image";
  credentials: CredentialStatus[];
  models: ModelsOut;
  onClose: () => void;
  onConfirm: (selection: SwitchSelection) => void;
}

export function findAlternativeCandidates(
  currentProvider: Provider,
  output: "caption" | "caption_and_image",
  credentials: CredentialStatus[],
  models: ModelsOut,
): SwitchSelection[] {
  const validProviders = getValidProviders(credentials).filter((p) => p !== currentProvider);
  const candidates: SwitchSelection[] = [];

  for (const provider of validProviders) {
    const textModels = getProviderModels(models, provider, "text");
    const imageModels = getProviderModels(models, provider, "image");
    const firstText = textModels[0];
    const firstImage = imageModels[0];
    if (!firstText) {
      continue;
    }
    if (output === "caption_and_image" && !firstImage) {
      continue;
    }
    candidates.push({
      provider,
      text_model: firstText.id,
      image_model: output === "caption_and_image" ? (firstImage?.id ?? null) : null,
    });
  }

  return candidates;
}

export function SwitchProviderDialog({
  open,
  currentProvider,
  output,
  credentials,
  models,
  onClose,
  onConfirm,
}: SwitchProviderDialogProps) {
  const candidates = useMemo(
    () => findAlternativeCandidates(currentProvider, output, credentials, models),
    [credentials, currentProvider, models, output],
  );
  const [selectedIndex, setSelectedIndex] = useState(0);
  const isVisible = open && candidates.length > 0;

  if (!isVisible) {
    return null;
  }

  const candidate = candidates[selectedIndex] ?? candidates[0];
  if (!candidate) {
    return null;
  }

  const textModelEntry = getProviderModels(models, candidate.provider, "text").find(
    (m) => m.id === candidate.text_model,
  );
  const imageModelEntry = candidate.image_model
    ? getProviderModels(models, candidate.provider, "image").find(
        (m) => m.id === candidate.image_model,
      )
    : undefined;

  return (
    <Dialog title={`Try with ${PROVIDER_LABELS[candidate.provider]}`} onClose={onClose}>
      {candidates.length > 1 && (
        <label htmlFor="switch-provider-select">
          Provider
          <select
            id="switch-provider-select"
            value={selectedIndex}
            onChange={(e) => setSelectedIndex(Number(e.target.value))}
          >
            {candidates.map((c, idx) => (
              <option key={c.provider} value={idx}>
                {PROVIDER_LABELS[c.provider]}
              </option>
            ))}
          </select>
        </label>
      )}

      <p>
        Switch to <strong>{PROVIDER_LABELS[candidate.provider]}</strong> using text model{" "}
        <strong>{textModelEntry?.display_name ?? candidate.text_model}</strong>
        {candidate.image_model && (
          <>
            {" "}
            and image model{" "}
            <strong>{imageModelEntry?.display_name ?? candidate.image_model}</strong>
          </>
        )}
        .
      </p>

      <div className="mt-6 flex flex-wrap justify-end gap-2">
        <button type="button" data-autofocus onClick={onClose}>
          Cancel
        </button>
        <button type="button" className="btn-main" onClick={() => onConfirm(candidate)}>
          Switch and generate
        </button>
      </div>
    </Dialog>
  );
}
