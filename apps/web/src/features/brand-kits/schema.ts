import { z } from "zod";

// The same limits and messages as `apps/api/app/schemas/brand_kits.py` (FR-002 to FR-005).
export const COLOR_ROLES = ["primary", "secondary", "accent", "neutral", "background"] as const;
export const FONT_FALLBACKS = ["serif", "sans-serif", "monospace"] as const;
export const MAX_COLORS = 10;
export const MAX_KITS = 20;
export const HEX_PATTERN = /^#[0-9A-Fa-f]{6}$/;

const fontSchema = z.object({
  family: z
    .string()
    .trim()
    .min(1, "Enter a font name.")
    .max(60, "Font name must be 60 characters or fewer."),
  fallback: z.enum(FONT_FALLBACKS),
});

export const brandKitSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Enter a name for this Brand Kit.")
    .max(60, "Name must be 60 characters or fewer."),
  colors: z
    .array(
      z.object({
        hex: z.string().regex(HEX_PATTERN, "Use a color like #1A2B3C."),
        label: z.string().trim().max(40, "Label must be 40 characters or fewer."),
        role: z.enum(COLOR_ROLES),
      }),
    )
    .min(1, "Choose between 1 and 10 colors.")
    .max(MAX_COLORS, "Choose between 1 and 10 colors.")
    .refine((colors) => colors.filter((color) => color.role === "primary").length === 1, {
      error: "Choose exactly one primary color.",
    }),
  fonts: z.object({ heading: fontSchema, body: fontSchema }),
});

export type BrandKitValues = z.infer<typeof brandKitSchema>;
