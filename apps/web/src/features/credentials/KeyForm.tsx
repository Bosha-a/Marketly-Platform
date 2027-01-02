"use client";

import React, { useEffect, useRef, useState } from "react";
import { ErrorNotice } from "@/components/ErrorNotice";
import { ApiRequestError } from "@/lib/errors";
import type { ProviderInfo } from "./providers";

const FORMAT_CODES: ReadonlySet<string> = new Set(["credentials.bad_format", "validation.failed"]);

/** True when the key was stored but the provider couldn't be reached to check it. */
export function wasSavedUnchecked(error: unknown): boolean {
  return error instanceof ApiRequestError && error.details.key_saved === true;
}

export interface KeyFormProps {
  provider: ProviderInfo;
  onSave: (apiKey: string) => Promise<unknown>;
  /** The key is stored. `error` is set when it couldn't be checked. */
  onSaved: (error: unknown) => void;
  onCancel: () => void;
}

/**
 * The key is read from the input once, at submit, and the input is emptied as soon as the request
 * settles. It is never in React state, the query cache, storage or the URL (KEY-R6).
 */
export function KeyForm({ provider, onSave, onSaved, onCancel }: KeyFormProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const savingRef = useRef(false);
  const [saving, setSaving] = useState(false);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const id = `${provider.id}-api-key`;

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    if (savingRef.current) {
      return;
    }
    setFieldError(null);
    setError(null);
    if (!inputRef.current?.value.trim()) {
      setFieldError(`Paste your ${provider.name} API key.`);
      return;
    }
    savingRef.current = true;
    setSaving(true);
    try {
      await onSave(inputRef.current.value.trim());
      onSaved(null);
    } catch (reason) {
      if (wasSavedUnchecked(reason)) {
        onSaved(reason);
      } else if (reason instanceof ApiRequestError && FORMAT_CODES.has(reason.code)) {
        setFieldError(provider.formatHint);
      } else {
        setError(reason);
      }
    } finally {
      form.reset();
      savingRef.current = false;
      setSaving(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate autoComplete="off" className="grid max-w-lg gap-4">
      <div className="grid gap-1">
        <label htmlFor={id}>Paste your {provider.name} API key</label>
        <input
          ref={inputRef}
          id={id}
          name="api_key"
          type="password"
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          data-1p-ignore
          data-lpignore="true"
          data-bwignore
          aria-invalid={fieldError ? true : undefined}
          aria-describedby={fieldError ? `${id}-error ${id}-help` : `${id}-help`}
        />
        {fieldError && (
          <p id={`${id}-error`} role="alert" className="text-sm">
            {fieldError}
          </p>
        )}
        <p id={`${id}-help`} className="text-sm text-ink-soft">
          <a href={provider.keyPage} target="_blank" rel="noopener noreferrer">
            Get a key from {provider.title}
          </a>{" "}
          (opens in a new tab). Your key is encrypted and never shown again.
        </p>
      </div>
      {error !== null && <ErrorNotice error={error} />}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className="btn-main" disabled={saving}>
          {saving ? "Checking your key…" : "Save key"}
        </button>
        <button type="button" onClick={onCancel} disabled={saving}>
          Cancel
        </button>
      </div>
    </form>
  );
}
