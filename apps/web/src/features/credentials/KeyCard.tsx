"use client";

import React, { useState } from "react";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { ErrorNotice } from "@/components/ErrorNotice";
import { ApiRequestError } from "@/lib/errors";
import { KeyForm, wasSavedUnchecked } from "./KeyForm";
import type { ProviderInfo } from "./providers";
import type { CredentialStatus } from "./useCredentials";

const BADGES = {
  valid: { label: "Valid", tone: "bg-success-bg text-success" },
  invalid: { label: "Invalid", tone: "bg-error-bg text-error" },
  unverified: { label: "Not verified", tone: "bg-warning-bg text-warning" },
  missing: { label: "Not added", tone: "bg-stage text-ink" },
} as const;

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

export function checkedAgo(iso: string, now: number = Date.now()): string {
  const seconds = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  const format = new Intl.RelativeTimeFormat("en", { numeric: "always" });
  for (const [unit, size] of UNITS) {
    if (seconds >= size) {
      return `Checked ${format.format(-Math.floor(seconds / size), unit)}`;
    }
  }
  return "Checked just now";
}

export interface KeyCardProps {
  provider: ProviderInfo;
  credential: CredentialStatus | undefined;
  onSave: (apiKey: string) => Promise<unknown>;
  onVerify: () => Promise<unknown>;
  onRemove: () => Promise<unknown>;
}

export function KeyCard({ provider, credential, onSave, onVerify, onRemove }: KeyCardProps) {
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const configured = credential?.configured === true;
  const status = configured ? (credential.status ?? "unverified") : "missing";
  const badge = BADGES[status];
  const unreachable =
    wasSavedUnchecked(error) || (error instanceof ApiRequestError && error.status === 502);

  async function recheck() {
    setChecking(true);
    setError(null);
    try {
      await onVerify();
    } catch (reason) {
      setError(reason);
    } finally {
      setChecking(false);
    }
  }

  return (
    <section
      aria-labelledby={`${provider.id}-title`}
      className="grid gap-4 border-t border-line py-6"
    >
      <div className="flex flex-wrap items-center gap-3">
        <h2 id={`${provider.id}-title`}>{provider.title}</h2>
        <span className={`rounded-full px-3 py-1 text-sm font-semibold ${badge.tone}`}>
          {badge.label}
        </span>
      </div>

      {configured && (
        <p className="text-ink-soft">
          {credential.key_hint && <span className="mr-4">Key ending {credential.key_hint}</span>}
          {credential.last_verified_at && <span>{checkedAgo(credential.last_verified_at)}</span>}
        </p>
      )}
      {status === "invalid" && <p>This key was rejected by {provider.name}.</p>}
      {status === "valid" && credential?.last_error_code === "provider.quota_exceeded" && (
        <p className="rounded-lg bg-warning-bg px-4 py-3 text-warning">
          This key works, but your {provider.name} account is out of quota.
        </p>
      )}

      <p role="status" className="empty:hidden">
        {checking ? "Checking your key…" : ""}
      </p>
      {unreachable ? (
        <p role="alert">
          {wasSavedUnchecked(error) ? "Your key was saved, but we" : "We"} couldn&apos;t reach{" "}
          {provider.name}. Try again.
        </p>
      ) : (
        error !== null && <ErrorNotice error={error} />
      )}

      {editing ? (
        <KeyForm
          provider={provider}
          onSave={onSave}
          onSaved={(reason) => {
            setError(reason);
            setEditing(false);
          }}
          onCancel={() => setEditing(false)}
        />
      ) : (
        <div className="flex flex-wrap gap-2">
          {configured ? (
            <>
              <button
                type="button"
                aria-label={`Re-check ${provider.name} key`}
                onClick={() => void recheck()}
                disabled={checking}
              >
                Re-check
              </button>
              <button
                type="button"
                aria-label={`${status === "invalid" ? "Re-enter" : "Replace"} ${provider.name} key`}
                onClick={() => {
                  setError(null);
                  setEditing(true);
                }}
                disabled={checking}
              >
                {status === "invalid" ? "Re-enter" : "Replace"}
              </button>
              <button
                type="button"
                className="btn-quiet btn-danger"
                aria-label={`Remove ${provider.name} key`}
                onClick={() => setRemoving(true)}
                disabled={checking}
              >
                Remove
              </button>
            </>
          ) : (
            <button
              type="button"
              aria-label={`Add key for ${provider.name}`}
              onClick={() => setEditing(true)}
            >
              Add key
            </button>
          )}
        </div>
      )}

      {removing && (
        <ConfirmDialog
          title={`Remove your ${provider.name} key?`}
          confirmLabel="Remove key"
          busyLabel="Removing…"
          onConfirm={async () => {
            await onRemove();
            setError(null);
          }}
          onClose={() => setRemoving(false)}
        >
          <p>
            Generations with {provider.name} will stop working until you add a new key.
          </p>
        </ConfirmDialog>
      )}
    </section>
  );
}
