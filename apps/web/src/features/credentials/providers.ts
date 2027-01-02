import type { components } from "@marketly/api-client";

export type Provider = components["schemas"]["Provider"];

export interface ProviderInfo {
  id: Provider;
  /** Used in sentences: "Paste your OpenAI API key". */
  name: string;
  title: string;
  keyPage: string;
  formatHint: string;
}

export const KEY_PROVIDERS: readonly ProviderInfo[] = [
  {
    id: "gemini",
    name: "Gemini",
    title: "Google Gemini",
    keyPage: "https://aistudio.google.com/app/apikey",
    formatHint: "This doesn't look like a Gemini key (it should start with AIza or AQ.).",
  },
  {
    id: "openai",
    name: "OpenAI",
    title: "OpenAI",
    keyPage: "https://platform.openai.com/api-keys",
    formatHint: "This doesn't look like an OpenAI key (it should start with sk-).",
  },
];
