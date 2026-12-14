import type { components } from "@marketly/api-client";

export type Provider = components["schemas"]["Provider"];

export interface NextStep {
  instruction: string;
  linkLabel?: string;
  href?: string;
  external: boolean;
  canOfferSwitch: boolean;
}

export const PROVIDER_BILLING_URLS: Record<Provider, string> = {
  gemini: "https://aistudio.google.com/app/plan_information",
  openai: "https://platform.openai.com/settings/organization/billing/overview",
};

export const PROVIDER_LABELS: Record<Provider, string> = {
  gemini: "Gemini",
  openai: "OpenAI",
};

export function getNextStep(
  code: string,
  provider: Provider,
  details?: Record<string, unknown>,
): NextStep {
  switch (code) {
    case "credentials.missing":
    case "credentials.invalid":
    case "credentials.bad_format":
    case "credentials.not_found":
    case "provider.invalid_credentials":
      return {
        instruction: `Check or replace your ${PROVIDER_LABELS[provider]} key in Settings → API keys.`,
        linkLabel: "Open API keys settings",
        href: "/settings/api-keys",
        external: false,
        canOfferSwitch: true,
      };
    case "provider.quota_exceeded":
      return {
        instruction: `Add credit or check your ${PROVIDER_LABELS[provider]} billing limits, or try another provider.`,
        linkLabel: `Open ${PROVIDER_LABELS[provider]} billing`,
        href: PROVIDER_BILLING_URLS[provider],
        external: true,
        canOfferSwitch: true,
      };
    case "provider.content_blocked":
      return {
        instruction: "Reword your brief to remove sensitive phrasing, then try again.",
        external: false,
        canOfferSwitch: false,
      };
    case "provider.model_unavailable": {
      const settingsUrl =
        details && typeof details.settings_url === "string" ? details.settings_url : undefined;
      if (settingsUrl) {
        return {
          instruction:
            "Verify your organization in your provider settings, or switch to another provider.",
          linkLabel: `Open ${PROVIDER_LABELS[provider]} settings`,
          href: settingsUrl,
          external: true,
          canOfferSwitch: true,
        };
      }
      return {
        instruction:
          "Confirm this model is enabled on your provider account, or choose another model or provider.",
        external: false,
        canOfferSwitch: true,
      };
    }
    case "provider.rate_limited":
      return {
        instruction: "Wait a moment and try again, or switch to another provider.",
        external: false,
        canOfferSwitch: true,
      };
    case "provider.timeout":
      return {
        instruction: "The provider took too long to reply. Try again or switch providers.",
        external: false,
        canOfferSwitch: true,
      };
    case "provider.unavailable":
      return {
        instruction: "The provider is temporarily unavailable. Try again later or switch providers.",
        external: false,
        canOfferSwitch: true,
      };
    case "provider.bad_response":
      return {
        instruction: "The provider returned an unusable response. Try again or switch providers.",
        external: false,
        canOfferSwitch: true,
      };
    case "generation.interrupted":
      return {
        instruction: "This generation was interrupted. Generate again to create a new post.",
        external: false,
        canOfferSwitch: false,
      };
    default:
      return {
        instruction: "Something went wrong. Please try again.",
        external: false,
        canOfferSwitch: false,
      };
  }
}
