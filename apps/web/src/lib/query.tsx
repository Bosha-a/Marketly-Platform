"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import React, { useState, type ReactNode } from "react";
import { ApiRequestError } from "./errors";

/** Keys shared between screens. Content keys live in `features/library/useLibrary.ts`. */
export const queryKeys = {
  brandKits: ["brand-kits"] as const,
  credentials: ["credentials"] as const,
  models: ["models"] as const,
};

export function shouldRetry(failureCount: number, error: unknown): boolean {
  const status = error instanceof ApiRequestError ? error.status : null;
  if (status !== null && status >= 400 && status < 500) {
    return false;
  }
  return failureCount < 2;
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: shouldRetry, staleTime: 30_000 } },
  });
}

export function QueryProvider({ children }: { children: ReactNode }) {
  const [client] = useState(createQueryClient);
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
