"use client";

import { useBrandKits } from "@/features/brand-kits/useBrandKits";
import { useCredentials } from "@/features/credentials/useCredentials";
import { useModels } from "@/features/models/useModels";

/** Everything the Generate form and the Regenerate dialog offer as choices. */
export function useSetup() {
  const brandKits = useBrandKits();
  const credentials = useCredentials().query;
  const models = useModels();
  const all = [brandKits, credentials, models];

  return {
    brandKits: brandKits.data,
    credentials: credentials.data,
    models: models.data,
    isLoading: all.some((query) => query.isLoading),
    // A failed background refresh keeps the choices already on screen.
    error: all.find((query) => query.isError && !query.data)?.error ?? null,
    retry: () => {
      for (const query of all) {
        if (query.isError) void query.refetch();
      }
    },
  };
}
