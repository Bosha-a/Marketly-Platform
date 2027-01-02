"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import React, { useEffect, useState } from "react";
import type { components } from "@marketly/api-client";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Checklist } from "@/features/onboarding/Checklist";
import { contentKeys } from "@/features/library/useLibrary";
import { refreshModelsAfter } from "@/features/models/useModels";
import { useNewPostKey } from "@/features/shell/AppShell";
import { api } from "@/lib/api";
import { errorText, unwrap } from "@/lib/errors";
import { GenerateForm } from "./GenerateForm";
import { PROVIDER_LABELS } from "./nextSteps";
import { ProgressPanel } from "./ProgressPanel";
import { ResultPanel } from "./ResultPanel";
import {
  findAlternativeCandidates,
  SwitchProviderDialog,
  type SwitchSelection,
} from "./SwitchProviderDialog";
import { isTerminalStatus, useGeneration } from "./useGeneration";
import { useSetup } from "./useSetup";

type GenerationCreate = components["schemas"]["GenerationCreate"];

export function GenerateScreen() {
  const newPostKey = useNewPostKey();
  return (
    <>
      <h1 className="mb-6">Generate a post</h1>
      <GenerateWorkspace key={newPostKey} />
    </>
  );
}

function GenerateWorkspace() {
  const setup = useSetup();
  const queryClient = useQueryClient();
  const [active, setActive] = useState<{ id: string; request: GenerationCreate } | null>(null);
  const [switchOpen, setSwitchOpen] = useState(false);
  const { generation, error, timedOut, cancel, isCanceling, cancelError } = useGeneration(
    active?.id ?? null,
  );
  const status = generation?.status;

  // A saved post belongs in the library and in Recent posts straight away.
  useEffect(() => {
    if (isTerminalStatus(status)) {
      void queryClient.invalidateQueries({ queryKey: contentKeys.lists() });
    }
  }, [queryClient, status, active?.id]);

  const switchProvider = useMutation({
    mutationFn: async (selection: SwitchSelection) => {
      const request: GenerationCreate = { ...active!.request, ...selection };
      const created = unwrap(
        await api.POST("/api/v1/generations", {
          body: request,
          params: { header: { "Idempotency-Key": crypto.randomUUID() } },
        }),
      );
      return { id: created.id, request };
    },
    onSuccess: setActive,
  });

  if (setup.error) {
    return <ErrorNotice error={setup.error} onRetry={setup.retry} />;
  }

  const credentials = setup.credentials ?? [];
  const models = setup.models ?? { providers: {} };
  const output = active?.request.output ?? "caption_and_image";
  const alternative =
    generation && active
      ? findAlternativeCandidates(generation.provider, output, credentials, models)[0]
      : undefined;

  return (
    <>
      <Checklist />
      <div className="grid items-start gap-12 shell:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] shell:gap-16">
        <GenerateForm
          brandKits={setup.brandKits ?? []}
          credentials={credentials}
          models={models}
          isLoading={setup.isLoading}
          onRefused={(code) => refreshModelsAfter(queryClient, code)}
        onSubmitted={(created, request) => {
            switchProvider.reset();
            setActive({ id: created.id, request });
          }}
        />

        {active && (
          <section aria-labelledby="your-post-title" className="grid gap-4">
            <h2 id="your-post-title">Your post</h2>
            {generation ? (
              <>
                <ProgressPanel
                  generation={generation}
                  timedOut={timedOut}
                  isCanceling={isCanceling}
                  cancelError={cancelError ? errorText(cancelError) : null}
                  onCancel={cancel}
                  alternativeProvider={
                    alternative
                      ? {
                          provider: alternative.provider,
                          label: PROVIDER_LABELS[alternative.provider],
                          onOpenSwitch: () => setSwitchOpen(true),
                        }
                      : null
                  }
                />
                <ResultPanel generation={generation} />
                <SwitchProviderDialog
                  open={switchOpen}
                  currentProvider={generation.provider}
                  output={output}
                  credentials={credentials}
                  models={models}
                  onClose={() => setSwitchOpen(false)}
                  onConfirm={(selection) => {
                    setSwitchOpen(false);
                    switchProvider.mutate(selection);
                  }}
                />
              </>
            ) : error ? (
              <ErrorNotice error={error} />
            ) : (
              <p role="status">Starting…</p>
            )}
            {switchProvider.isPending && <p role="status">Switching provider…</p>}
            {switchProvider.error && <ErrorNotice error={switchProvider.error} />}
          </section>
        )}
      </div>
    </>
  );
}
