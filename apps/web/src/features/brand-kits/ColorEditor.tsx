"use client";

import React from "react";
import { useFieldArray, useWatch, type UseFormReturn } from "react-hook-form";
import { COLOR_ROLES, HEX_PATTERN, MAX_COLORS, type BrandKitValues } from "./schema";

const ROLE_LABELS: Record<(typeof COLOR_ROLES)[number], string> = {
  primary: "Primary",
  secondary: "Secondary",
  accent: "Accent",
  neutral: "Neutral",
  background: "Background",
};

export function ColorEditor({ form }: { form: UseFormReturn<BrandKitValues> }) {
  const { control, register, setValue, formState } = form;
  const { fields, append, remove } = useFieldArray({ control, name: "colors" });
  const colors = useWatch({ control, name: "colors" });
  const errors = formState.errors.colors;
  const groupError = errors?.root?.message ?? errors?.message;

  return (
    <fieldset className="grid gap-4 border-t border-line pt-6">
      <legend className="float-left w-full text-xl leading-7 font-bold">Colors</legend>
      {fields.map((field, index) => {
        const hex = colors?.[index]?.hex ?? "";
        const valid = HEX_PATTERN.test(hex);
        const hexError = errors?.[index]?.hex?.message;
        const labelError = errors?.[index]?.label?.message;
        const id = `color-${index}`;
        return (
          <div
            key={field.id}
            role="group"
            aria-label={`Color ${index + 1}`}
            className="grid grid-cols-[3.5rem_minmax(0,1fr)] items-start gap-3 border-b border-line pb-4 sm:grid-cols-[3.5rem_9rem_minmax(0,1fr)_minmax(0,1fr)_auto]"
          >
            <div className="grid gap-1">
              <span aria-hidden="true">
                &nbsp;
              </span>
              <input
                type="color"
                aria-label={`Pick color ${index + 1}`}
                className="h-11 cursor-pointer p-1"
                value={valid ? hex.toLowerCase() : "#ffffff"}
                onChange={(event) =>
                  setValue(`colors.${index}.hex`, event.target.value.toUpperCase(), {
                    shouldDirty: true,
                    shouldValidate: formState.isSubmitted,
                  })
                }
              />
            </div>
            <div className="grid gap-1">
              <label htmlFor={`${id}-hex`}>Code</label>
              <input
                id={`${id}-hex`}
                maxLength={7}
                autoComplete="off"
                spellCheck={false}
                aria-invalid={hexError ? true : undefined}
                aria-describedby={hexError ? `${id}-hex-error` : undefined}
                {...register(`colors.${index}.hex`)}
              />
              {hexError && (
                <p id={`${id}-hex-error`} role="alert" className="text-sm">
                  {hexError}
                </p>
              )}
            </div>
            <div className="col-span-2 grid gap-1 sm:col-span-1">
              <label htmlFor={`${id}-role`}>Role</label>
              <select id={`${id}-role`} {...register(`colors.${index}.role`)}>
                {COLOR_ROLES.map((role) => (
                  <option key={role} value={role}>
                    {ROLE_LABELS[role]}
                  </option>
                ))}
              </select>
            </div>
            <div className="col-span-2 grid gap-1 sm:col-span-1">
              <label htmlFor={`${id}-label`}>Label (optional)</label>
              <input
                id={`${id}-label`}
                dir="auto"
                aria-invalid={labelError ? true : undefined}
                aria-describedby={labelError ? `${id}-label-error` : undefined}
                {...register(`colors.${index}.label`)}
              />
              {labelError && (
                <p id={`${id}-label-error`} role="alert" className="text-sm">
                  {labelError}
                </p>
              )}
            </div>
            <button
              type="button"
              className="btn-quiet btn-danger col-span-2 justify-self-start px-2 sm:col-span-1 sm:mt-7"
              aria-label={`Remove color ${index + 1}`}
              onClick={() => remove(index)}
              disabled={fields.length === 1}
            >
              Remove
            </button>
          </div>
        );
      })}
      {groupError && <p role="alert">{groupError}</p>}
      <button
        type="button"
        className="justify-self-start"
        onClick={() => append({ hex: "#FFFFFF", label: "", role: "secondary" })}
        disabled={fields.length >= MAX_COLORS}
      >
        Add a color
      </button>
    </fieldset>
  );
}
