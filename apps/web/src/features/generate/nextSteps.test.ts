import { describe, expect, it } from "vitest";

import { getNextStep, PROVIDER_BILLING_URLS } from "./nextSteps";

describe("getNextStep", () => {
  it("maps every provider.* and credentials.* code to a concrete next step", () => {
    const codes = [
      "credentials.missing",
      "credentials.invalid",
      "credentials.bad_format",
      "credentials.not_found",
      "provider.invalid_credentials",
      "provider.quota_exceeded",
      "provider.rate_limited",
      "provider.content_blocked",
      "provider.model_unavailable",
      "provider.timeout",
      "provider.unavailable",
      "provider.bad_response",
    ] as const;

    for (const code of codes) {
      const step = getNextStep(code, "openai");
      expect(step.instruction.length).toBeGreaterThan(10);
    }
  });

  it("links credential and invalid-key errors to /settings/api-keys", () => {
    for (const code of [
      "credentials.missing",
      "credentials.invalid",
      "credentials.bad_format",
      "credentials.not_found",
      "provider.invalid_credentials",
    ]) {
      const step = getNextStep(code, "gemini");
      expect(step.href).toBe("/settings/api-keys");
      expect(step.external).toBe(false);
    }
  });

  it("links quota_exceeded to the provider billing page", () => {
    const openaiStep = getNextStep("provider.quota_exceeded", "openai");
    expect(openaiStep.href).toBe(PROVIDER_BILLING_URLS.openai);
    expect(openaiStep.external).toBe(true);

    const geminiStep = getNextStep("provider.quota_exceeded", "gemini");
    expect(geminiStep.href).toBe(PROVIDER_BILLING_URLS.gemini);
    expect(geminiStep.external).toBe(true);
  });

  it("suggests rewording the brief for content_blocked", () => {
    const step = getNextStep("provider.content_blocked", "gemini");
    expect(step.instruction.toLowerCase()).toContain("reword");
    expect(step.href).toBeUndefined();
  });

  it("surfaces details.settings_url for org-verification model_unavailable errors", () => {
    const url = "https://platform.openai.com/settings/organization/general";
    const step = getNextStep("provider.model_unavailable", "openai", {
      settings_url: url,
    });
    expect(step.href).toBe(url);
    expect(step.external).toBe(true);
  });

  it("maps generation.interrupted to Generate again", () => {
    const step = getNextStep("generation.interrupted", "gemini");
    expect(step.instruction).toMatch(/generate again/i);
  });
});
