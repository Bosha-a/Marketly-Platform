"use client";

import Link from "next/link";
import React, { useEffect, useRef, useState } from "react";
import type { ApiError, components } from "@marketly/api-client";

import {
  api,
  redirectToSignIn,
  refreshAccessToken,
  withSuppressAuthRedirect,
} from "@/lib/api";

import { LOGO_MISSING_CODE, LogoOverlayPicker } from "./LogoOverlayPicker";
import { ModelPicker } from "./ModelPicker";
import { getNextStep } from "./nextSteps";
import { GOALS, OUTPUTS, PLATFORMS, generateFormSchema } from "./schema";

type BrandKitOut = components["schemas"]["BrandKitOut"];
type CredentialStatus = components["schemas"]["CredentialStatus"];
type GenerationCreate = components["schemas"]["GenerationCreate"];
type GenerationOut = components["schemas"]["GenerationOut"];
type LogoOverlay = components["schemas"]["LogoOverlay"];
type ModelsOut = components["schemas"]["ModelsOut"];
type Platform = components["schemas"]["Platform"];
type Provider = components["schemas"]["Provider"];

export interface GenerateFormApiClient {
  POST: (
    path: "/api/v1/generations",
    init: {
      body: GenerationCreate;
      headers: Record<string, string>;
    },
  ) => Promise<{ data?: GenerationOut; error?: ApiError; response: Response }>;
}

export interface GenerateFormProps {
  brandKits: BrandKitOut[];
  credentials: CredentialStatus[];
  models: ModelsOut;
  isLoading?: boolean;
  loadError?: string | null;
  client?: GenerateFormApiClient;
  refreshToken?: () => Promise<string | null>;
  onSubmitted: (generation: GenerationOut, request: GenerationCreate) => void;
}

const RATE_LIMIT_CODES: ReadonlySet<string> = new Set([
  "rate_limited.per_minute",
  "rate_limited.concurrent",
]);

const PLATFORM_LABELS: Record<Platform, string> = {
  facebook: "Facebook",
  instagram: "Instagram",
  linkedin: "LinkedIn",
};

const GOAL_LABELS: Record<(typeof GOALS)[number], string> = {
  awareness: "Awareness",
  promotion: "Promotion",
  engagement: "Engagement",
  announcement: "Announcement",
};

const OUTPUT_LABELS: Record<(typeof OUTPUTS)[number], string> = {
  caption_and_image: "Caption and image",
  caption: "Caption only",
};

export function GenerateForm({
  brandKits,
  credentials,
  models,
  isLoading = false,
  loadError = null,
  client,
  refreshToken = refreshAccessToken,
  onSubmitted,
}: GenerateFormProps) {
  const apiClient = client ?? (api as unknown as GenerateFormApiClient);

  const [brandKitId, setBrandKitId] = useState("");
  const [platform, setPlatform] = useState<Platform | "">("");
  const [provider, setProvider] = useState<Provider | "">("");
  const [textModel, setTextModel] = useState("");
  const [imageModel, setImageModel] = useState("");
  const [brief, setBrief] = useState("");
  const [goal, setGoal] = useState<(typeof GOALS)[number]>("awareness");
  const [callToAction, setCallToAction] = useState("");
  const [includeHashtags, setIncludeHashtags] = useState(true);
  const [output, setOutput] = useState<(typeof OUTPUTS)[number]>("caption_and_image");
  const [logoOverlay, setLogoOverlay] = useState<LogoOverlay | null>(null);

  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitError, setSubmitError] = useState<ApiError["error"] | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [cooldownUntilMs, setCooldownUntilMs] = useState<number | null>(null);

  const submittingRef = useRef(false);

  useEffect(() => {
    if (cooldownUntilMs === null) {
      return;
    }
    const remainingMs = Math.max(0, cooldownUntilMs - Date.now());
    const timer = setTimeout(() => {
      setCooldownUntilMs(null);
      // The 429 message names a delay that has now passed; drop it so it can't mislead.
      setSubmitError((current) =>
        current && RATE_LIMIT_CODES.has(current.code) ? null : current,
      );
    }, remainingMs);
    return () => {
      clearTimeout(timer);
    };
  }, [cooldownUntilMs]);

  if (isLoading) {
    return <p role="status">Loading generation setup…</p>;
  }

  if (loadError) {
    return <p role="alert">{loadError}</p>;
  }

  if (brandKits.length === 0) {
    return (
      <section aria-label="No Brand Kits" className="grid justify-items-start gap-4">
        <p>Create a Brand Kit before generating posts.</p>
        <Link href="/brand-kits/new" className="btn-main">
          Create a Brand Kit
        </Link>
      </section>
    );
  }

  const selectionComplete =
    Boolean(brandKitId) &&
    Boolean(platform) &&
    Boolean(provider) &&
    Boolean(textModel) &&
    (output === "caption" || Boolean(imageModel));

  function handleProviderChange(nextProvider: Provider | "") {
    setProvider(nextProvider);
    setTextModel("");
    setImageModel("");
  }

  function handleOutputChange(nextOutput: (typeof OUTPUTS)[number]) {
    setOutput(nextOutput);
    if (nextOutput === "caption") {
      setImageModel("");
      setLogoOverlay(null);
    }
  }

  function handleBrandKitChange(nextKitId: string) {
    setBrandKitId(nextKitId);
    // Each kit has its own logos, so a choice made for one kit doesn't carry over.
    setLogoOverlay(null);
  }

  async function postWithRetryOnce(
    body: GenerationCreate,
    idempotencyKey: string,
  ): Promise<{ data?: GenerationOut; error?: ApiError; response: Response }> {
    const first = await withSuppressAuthRedirect(() =>
      apiClient.POST("/api/v1/generations", {
        body,
        headers: { "Idempotency-Key": idempotencyKey },
      }),
    );

    if (
      first.response.status === 401 &&
      first.error?.error.code === "auth.token_expired"
    ) {
      const refreshed = await refreshToken();
      if (!refreshed) {
        redirectToSignIn();
        return first;
      }
      return apiClient.POST("/api/v1/generations", {
        body,
        headers: { "Idempotency-Key": idempotencyKey },
      });
    }

    return first;
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submittingRef.current || cooldownUntilMs !== null) {
      return;
    }

    setFieldErrors({});
    setSubmitError(null);

    const parsed = generateFormSchema.safeParse({
      brand_kit_id: brandKitId,
      platform,
      provider,
      text_model: textModel,
      image_model: output === "caption" ? null : imageModel || null,
      brief,
      goal,
      call_to_action: callToAction.trim() === "" ? null : callToAction.trim(),
      include_hashtags: includeHashtags,
      output,
      logo_overlay: output === "caption" ? null : logoOverlay,
    });

    if (!parsed.success) {
      const nextErrors: Record<string, string> = {};
      for (const issue of parsed.error.issues) {
        const key = issue.path[0] ? String(issue.path[0]) : "form";
        if (!nextErrors[key]) {
          nextErrors[key] = issue.message;
        }
      }
      setFieldErrors(nextErrors);
      return;
    }

    const payload: GenerationCreate = {
      brand_kit_id: parsed.data.brand_kit_id,
      platform: parsed.data.platform,
      provider: parsed.data.provider,
      text_model: parsed.data.text_model,
      image_model: parsed.data.output === "caption" ? null : (parsed.data.image_model ?? null),
      brief: parsed.data.brief,
      goal: parsed.data.goal,
      call_to_action: parsed.data.call_to_action ?? null,
      include_hashtags: parsed.data.include_hashtags,
      output: parsed.data.output,
      logo_overlay: parsed.data.output === "caption" ? null : (parsed.data.logo_overlay ?? null),
    };

    const idempotencyKey = crypto.randomUUID();
    submittingRef.current = true;
    setIsSubmitting(true);

    try {
      let result: Awaited<ReturnType<typeof postWithRetryOnce>>;
      try {
        result = await postWithRetryOnce(payload, idempotencyKey);
      } catch {
        // fetch rejects only on network failure (offline, DNS, CORS); there is no API error body.
        setSubmitError({
          code: "network.unreachable",
          message: "We couldn't reach the server. Check your connection and try again.",
          details: {},
          request_id: "",
        });
        return;
      }
      if (result.data) {
        onSubmitted(result.data, payload);
        return;
      }
      if (result.error) {
        setSubmitError(result.error.error);
        if (result.response.status === 429 && RATE_LIMIT_CODES.has(result.error.error.code)) {
          const rawDelay = result.error.error.details?.retry_after_s;
          const delayS = typeof rawDelay === "number" && rawDelay > 0 ? rawDelay : 10;
          setCooldownUntilMs(Date.now() + delayS * 1000);
        }
        const serverFields = result.error.error.details?.fields;
        if (serverFields && typeof serverFields === "object") {
          const mapped: Record<string, string> = {};
          for (const [k, v] of Object.entries(serverFields as Record<string, unknown>)) {
            if (typeof v === "string") {
              mapped[k] = v;
            }
          }
          setFieldErrors(mapped);
        }
      }
    } finally {
      submittingRef.current = false;
      setIsSubmitting(false);
    }
  }

  const nextStep =
    submitError && provider && submitError.code !== "network.unreachable"
      ? getNextStep(submitError.code, provider, submitError.details)
      : null;

  return (
    <form onSubmit={handleSubmit} noValidate className="grid grid-cols-[minmax(0,1fr)] gap-6">
      <div className="bubble">
        <label htmlFor="generate-brief" className="text-ink-soft">Brief</label>
        <textarea
          id="generate-brief"
          value={brief}
          onChange={(e) => setBrief(e.target.value)}
          dir="auto"
          rows={4}
          placeholder="What is the post about, and who is it for?"
        />
        {fieldErrors.brief && <p role="alert">{fieldErrors.brief}</p>}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1">
          <label htmlFor="generate-brand-kit">Brand Kit</label>
          <select
            id="generate-brand-kit"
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
          {fieldErrors.brand_kit_id && <p role="alert">{fieldErrors.brand_kit_id}</p>}
        </div>
        <div className="grid gap-1">
          <label htmlFor="generate-platform">Platform</label>
          <select
            id="generate-platform"
            value={platform}
            onChange={(e) => setPlatform(e.target.value as Platform | "")}
          >
            <option value="">Choose a platform</option>
            {PLATFORMS.map((p) => (
              <option key={p} value={p}>
                {PLATFORM_LABELS[p]}
              </option>
            ))}
          </select>
          {fieldErrors.platform && <p role="alert">{fieldErrors.platform}</p>}
        </div>
        <div className="grid gap-1">
          <label htmlFor="generate-output">Output</label>
          <select
            id="generate-output"
            value={output}
            onChange={(e) => handleOutputChange(e.target.value as (typeof OUTPUTS)[number])}
          >
            {OUTPUTS.map((opt) => (
              <option key={opt} value={opt}>
                {OUTPUT_LABELS[opt]}
              </option>
            ))}
          </select>
        </div>
        <div className="grid gap-1">
          <label htmlFor="generate-goal">Goal</label>
          <select
            id="generate-goal"
            value={goal}
            onChange={(e) => setGoal(e.target.value as (typeof GOALS)[number])}
          >
            {GOALS.map((g) => (
              <option key={g} value={g}>
                {GOAL_LABELS[g]}
              </option>
            ))}
          </select>
          {fieldErrors.goal && <p role="alert">{fieldErrors.goal}</p>}
        </div>
      </div>
      <div className="grid gap-1">
        <label htmlFor="generate-cta">Call to action (optional)</label>
        <input
          id="generate-cta"
          type="text"
          value={callToAction}
          onChange={(e) => setCallToAction(e.target.value)}
          dir="auto"
        />
        {fieldErrors.call_to_action && <p role="alert">{fieldErrors.call_to_action}</p>}
      </div>
      <div className="grid gap-1">
        <label htmlFor="generate-hashtags" className="flex items-center gap-3 font-normal">
          <input
            id="generate-hashtags"
            type="checkbox"
            checked={includeHashtags}
            onChange={(e) => setIncludeHashtags(e.target.checked)}
          />
          Include hashtags
        </label>
      </div>

      <LogoOverlayPicker
        brandKit={brandKits.find((kit) => kit.id === brandKitId) ?? null}
        output={output}
        value={logoOverlay}
        onChange={setLogoOverlay}
        error={submitError}
      />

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

      {submitError && submitError.code !== LOGO_MISSING_CODE && (
        <div role="alert" className="grid justify-items-start gap-2 rounded-lg bg-error-bg p-4">
          <p>{submitError.message}</p>
          {nextStep && (
            <>
              <p>{nextStep.instruction}</p>
              {nextStep.href && nextStep.linkLabel && (
                <a
                  href={nextStep.href}
                  target={nextStep.external ? "_blank" : undefined}
                  rel={nextStep.external ? "noreferrer" : undefined}
                >
                  {nextStep.linkLabel}
                </a>
              )}
            </>
          )}
        </div>
      )}

      <button
        type="submit"
        className="btn-main w-full sm:w-44"
        disabled={!selectionComplete || isSubmitting || cooldownUntilMs !== null}
      >
        {isSubmitting ? "Starting…" : "Generate"}
      </button>
    </form>
  );
}
