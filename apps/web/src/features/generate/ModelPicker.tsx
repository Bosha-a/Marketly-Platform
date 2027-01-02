"use client";

import Link from "next/link";
import React from "react";
import type { components } from "@marketly/api-client";

import { PROVIDER_LABELS } from "./nextSteps";
import { PROVIDERS } from "./schema";

type CredentialStatus = components["schemas"]["CredentialStatus"];
type ModelOut = components["schemas"]["ModelOut"];
type ModelsOut = components["schemas"]["ModelsOut"];
type Provider = components["schemas"]["Provider"];

export interface ModelPickerProps {
  models: ModelsOut;
  credentials: CredentialStatus[];
  provider: Provider | "";
  textModel: string;
  imageModel: string;
  output: "caption" | "caption_and_image";
  onProviderChange: (provider: Provider | "") => void;
  onTextModelChange: (modelId: string) => void;
  onImageModelChange: (modelId: string) => void;
  fieldErrors?: Record<string, string>;
}

export function getValidProviders(credentials: CredentialStatus[]): Provider[] {
  const validSet = new Set<Provider>();
  for (const cred of credentials) {
    if (cred.status === "valid") {
      validSet.add(cred.provider);
    }
  }
  return PROVIDERS.filter((p) => validSet.has(p));
}

export function getProviderModels(
  models: ModelsOut,
  provider: Provider | "",
  kind: "text" | "image",
): ModelOut[] {
  if (!provider) {
    return [];
  }
  const byKind = models.providers[provider];
  if (!byKind) {
    return [];
  }
  return byKind[kind] ?? [];
}

export function ModelPicker({
  models,
  credentials,
  provider,
  textModel,
  imageModel,
  output,
  onProviderChange,
  onTextModelChange,
  onImageModelChange,
  fieldErrors,
}: ModelPickerProps) {
  const validProviders = getValidProviders(credentials);
  const missingAnyKey = validProviders.length < PROVIDERS.length;
  const textModels = getProviderModels(models, provider, "text");
  const imageModels = getProviderModels(models, provider, "image");

  return (
    <fieldset className="grid gap-4 border-t border-line pt-6">
      <legend className="float-left w-full text-xl leading-7 font-bold">Provider and models</legend>

      <div className="grid gap-1">
        <label htmlFor="generate-provider">Provider</label>
        <select
          id="generate-provider"
          value={provider}
          onChange={(e) => onProviderChange(e.target.value as Provider | "")}
        >
          <option value="">Choose a provider</option>
          {validProviders.map((p) => (
            <option key={p} value={p}>
              {PROVIDER_LABELS[p]}
            </option>
          ))}
        </select>
        {fieldErrors?.provider && <p role="alert">{fieldErrors.provider}</p>}
      </div>

      {missingAnyKey && (
        <p>
          Need to configure a provider key? <Link href="/settings/api-keys">Settings → API keys</Link>
        </p>
      )}

      <div className="grid gap-1">
        <label htmlFor="generate-text-model">Text model</label>
        <select
          id="generate-text-model"
          value={textModel}
          disabled={!provider}
          onChange={(e) => onTextModelChange(e.target.value)}
        >
          <option value="">Choose a text model</option>
          {textModels.map((m) => (
            <option key={m.id} value={m.id}>
              {m.display_name}
            </option>
          ))}
        </select>
        {fieldErrors?.text_model && <p role="alert">{fieldErrors.text_model}</p>}
      </div>

      {output === "caption_and_image" && (
        <div className="grid gap-1">
          <label htmlFor="generate-image-model">Image model</label>
          <select
            id="generate-image-model"
            value={imageModel}
            disabled={!provider}
            onChange={(e) => onImageModelChange(e.target.value)}
          >
            <option value="">Choose an image model</option>
            {imageModels.map((m) => (
              <option key={m.id} value={m.id}>
                {m.display_name}
              </option>
            ))}
          </select>
          {fieldErrors?.image_model && <p role="alert">{fieldErrors.image_model}</p>}
        </div>
      )}
    </fieldset>
  );
}
