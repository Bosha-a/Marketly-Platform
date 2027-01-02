"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import React, { useState } from "react";
import { useForm, useWatch, type FieldPath } from "react-hook-form";
import { ErrorNotice } from "@/components/ErrorNotice";
import { Field } from "@/components/Field";
import { ApiRequestError, ERROR_MESSAGES } from "@/lib/errors";
import { ColorEditor } from "./ColorEditor";
import { FontPreview } from "./FontPreview";
import { brandKitSchema, FONT_FALLBACKS, type BrandKitValues } from "./schema";
import type { BrandKit } from "./useBrandKits";

const NEW_KIT: BrandKitValues = {
  name: "",
  colors: [{ hex: "#7C3AED", label: "", role: "primary" }],
  fonts: {
    heading: { family: "", fallback: "sans-serif" },
    body: { family: "", fallback: "sans-serif" },
  },
};

const FALLBACK_LABELS: Record<(typeof FONT_FALLBACKS)[number], string> = {
  serif: "Serif",
  "sans-serif": "Sans serif",
  monospace: "Monospace",
};

// Only names this form has; anything else the API reports is shown as a general error.
const FORM_FIELD =
  /^(name|colors|colors\.\d+\.(hex|label|role)|fonts\.(heading|body)\.(family|fallback))$/;

export interface BrandKitFormProps {
  kit?: BrandKit;
  submitLabel: string;
  onSubmit: (values: BrandKitValues) => Promise<unknown>;
}

export function BrandKitForm({ kit, submitLabel, onSubmit }: BrandKitFormProps) {
  const [error, setError] = useState<unknown>(null);
  const form = useForm<BrandKitValues>({
    resolver: zodResolver(brandKitSchema),
    defaultValues: kit
      ? {
          name: kit.name,
          colors: kit.colors.map((color) => ({ ...color, label: color.label ?? "" })),
          fonts: kit.fonts,
        }
      : NEW_KIT,
  });
  const { register, handleSubmit, formState } = form;
  const fonts = useWatch({ control: form.control, name: "fonts" });

  async function submit(values: BrandKitValues) {
    setError(null);
    try {
      await onSubmit(values);
    } catch (reason) {
      if (reason instanceof ApiRequestError) {
        if (reason.code === "brand_kit.name_taken") {
          form.setError("name", { message: ERROR_MESSAGES[reason.code] }, { shouldFocus: true });
          return;
        }
        const fields = Object.entries((reason.details.fields ?? {}) as Record<string, unknown>);
        const known = fields.filter(([name]) => FORM_FIELD.test(name));
        if (known.length > 0) {
          known.forEach(([name, message], index) =>
            form.setError(
              name as FieldPath<BrandKitValues>,
              { message: String(message) },
              { shouldFocus: index === 0 },
            ),
          );
          return;
        }
      }
      setError(reason);
    }
  }

  return (
    <form onSubmit={handleSubmit(submit)} noValidate className="grid max-w-3xl gap-6">
      <Field
        id="kit-name"
        label="Name"
        dir="auto"
        autoComplete="off"
        error={formState.errors.name?.message}
        {...register("name")}
      />

      <ColorEditor form={form} />

      <fieldset className="grid gap-4 border-t border-line pt-6">
        <legend className="float-left w-full text-xl leading-7 font-bold">Fonts</legend>
        {(["heading", "body"] as const).map((part) => (
          <div key={part} className="grid gap-4 sm:grid-cols-2">
            <Field
              id={`font-${part}`}
              label={part === "heading" ? "Heading font" : "Body font"}
              placeholder="For example, Noto Sans"
              autoComplete="off"
              error={formState.errors.fonts?.[part]?.family?.message}
              {...register(`fonts.${part}.family`)}
            />
            <div className="grid content-start gap-1">
              <label htmlFor={`font-${part}-fallback`}>
                {part === "heading" ? "Heading style" : "Body style"}
              </label>
              <select id={`font-${part}-fallback`} {...register(`fonts.${part}.fallback`)}>
                {FONT_FALLBACKS.map((fallback) => (
                  <option key={fallback} value={fallback}>
                    {FALLBACK_LABELS[fallback]}
                  </option>
                ))}
              </select>
            </div>
          </div>
        ))}
        <FontPreview fonts={fonts} />
      </fieldset>

      {error !== null && <ErrorNotice error={error} />}
      <button
        type="submit"
        className="btn-main w-full sm:w-44"
        disabled={formState.isSubmitting}
      >
        {formState.isSubmitting ? "Saving…" : submitLabel}
      </button>
    </form>
  );
}
