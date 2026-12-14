import { z } from "zod";

export const PLATFORMS = ["facebook", "instagram", "linkedin"] as const;
export const PROVIDERS = ["gemini", "openai"] as const;
export const GOALS = ["awareness", "promotion", "engagement", "announcement"] as const;
export const OUTPUTS = ["caption", "caption_and_image"] as const;
export const LOGO_KINDS = ["primary", "light", "icon"] as const;
export const LOGO_CORNERS = ["top_left", "top_right", "bottom_left", "bottom_right"] as const;

export const generateFormSchema = z
  .object({
    brand_kit_id: z.string().uuid("Choose a Brand Kit."),
    platform: z.enum(PLATFORMS, { error: "Choose a platform." }),
    provider: z.enum(PROVIDERS, { error: "Choose a provider." }),
    text_model: z.string().min(1, "Choose a text model."),
    image_model: z.string().nullable().optional(),
    brief: z
      .string()
      .min(10, "Brief must be at least 10 characters.")
      .max(2000, "Brief must be 2,000 characters or fewer."),
    goal: z.enum(GOALS, { error: "Choose a goal." }),
    call_to_action: z
      .string()
      .max(120, "Call to action must be 120 characters or fewer.")
      .nullable()
      .optional(),
    include_hashtags: z.boolean(),
    output: z.enum(OUTPUTS, { error: "Choose an output." }),
    logo_overlay: z
      .object({ logo: z.enum(LOGO_KINDS), position: z.enum(LOGO_CORNERS) })
      .nullable()
      .optional(),
  })
  .superRefine((val, ctx) => {
    if (val.output === "caption_and_image" && !val.image_model) {
      ctx.addIssue({
        code: "custom",
        path: ["image_model"],
        message: "Choose an image model.",
      });
    }
    if (val.output === "caption" && val.logo_overlay) {
      ctx.addIssue({
        code: "custom",
        path: ["logo_overlay"],
        message: "A logo needs an image. Choose caption and image, or turn the logo off.",
      });
    }
  });

export type GenerateFormInput = z.infer<typeof generateFormSchema>;
