"use client";

import React from "react";
import { ErrorNotice } from "@/components/ErrorNotice";
import { KeyCard } from "./KeyCard";
import { KEY_PROVIDERS } from "./providers";
import { useCredentials } from "./useCredentials";

export function ApiKeysScreen() {
  const { query, save, verify, remove } = useCredentials();

  return (
    <div className="max-w-3xl">
      <h1 className="mb-2">API keys</h1>
      <p className="mb-6">
        Marketly makes your posts with your own AI account. Add a key from at least one provider.
      </p>
      {query.data ? (
        KEY_PROVIDERS.map((provider) => (
          <KeyCard
            key={provider.id}
            provider={provider}
            credential={query.data.find((item) => item.provider === provider.id)}
            onSave={(apiKey) => save(provider.id, apiKey)}
            onVerify={() => verify(provider.id)}
            onRemove={() => remove(provider.id)}
          />
        ))
      ) : query.isError ? (
        <ErrorNotice error={query.error} onRetry={() => void query.refetch()} />
      ) : (
        <div role="status" aria-label="Loading API keys" className="grid gap-6">
          {KEY_PROVIDERS.map((provider) => (
            <div key={provider.id} className="h-36 animate-pulse rounded-lg bg-stage" />
          ))}
        </div>
      )}
    </div>
  );
}
