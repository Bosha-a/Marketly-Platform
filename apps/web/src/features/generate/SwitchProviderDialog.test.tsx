// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

import { SwitchProviderDialog } from "./SwitchProviderDialog";

type CredentialStatus = components["schemas"]["CredentialStatus"];
type ModelsOut = components["schemas"]["ModelsOut"];

const MODELS: ModelsOut = {
  providers: {
    gemini: {
      text: [
        {
          id: "fake-text-gemini",
          provider: "gemini",
          kind: "text",
          display_name: "Fake Gemini Text",
          aspect_ratios: [],
        },
      ],
      image: [
        {
          id: "fake-image-gemini",
          provider: "gemini",
          kind: "image",
          display_name: "Fake Gemini Image",
          aspect_ratios: ["1:1", "4:5", "1.91:1"],
        },
      ],
    },
    openai: {
      text: [
        {
          id: "fake-text-openai",
          provider: "openai",
          kind: "text",
          display_name: "Fake OpenAI Text",
          aspect_ratios: [],
        },
      ],
      image: [
        {
          id: "fake-image-openai",
          provider: "openai",
          kind: "image",
          display_name: "Fake OpenAI Image",
          aspect_ratios: ["1:1", "4:5", "1.91:1"],
        },
      ],
    },
  },
};

describe("SwitchProviderDialog", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders nothing when no alternative provider has a valid key", () => {
    const creds: CredentialStatus[] = [
      {
        provider: "openai",
        configured: true,
        key_hint: "…1234",
        status: "valid",
        last_verified_at: null,
        last_error_code: null,
      },
      {
        provider: "gemini",
        configured: true,
        key_hint: "…9999",
        status: "invalid",
        last_verified_at: null,
        last_error_code: "provider.invalid_credentials",
      },
    ];

    const { container } = render(
      <SwitchProviderDialog
        open
        currentProvider="openai"
        output="caption_and_image"
        credentials={creds}
        models={MODELS}
        onClose={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    expect(container).toBeEmptyDOMElement();
  });

  it("names the candidate provider and both models, and sends nothing until Switch and generate", () => {
    const creds: CredentialStatus[] = [
      {
        provider: "openai",
        configured: true,
        key_hint: "…1234",
        status: "valid",
        last_verified_at: null,
        last_error_code: null,
      },
      {
        provider: "gemini",
        configured: true,
        key_hint: "…5678",
        status: "valid",
        last_verified_at: null,
        last_error_code: null,
      },
    ];
    const onConfirm = vi.fn();
    const onClose = vi.fn();

    render(
      <SwitchProviderDialog
        open
        currentProvider="openai"
        output="caption_and_image"
        credentials={creds}
        models={MODELS}
        onClose={onClose}
        onConfirm={onConfirm}
      />,
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(/gemini/i);
    expect(dialog).toHaveTextContent(/Fake Gemini Text/);
    expect(dialog).toHaveTextContent(/Fake Gemini Image/);
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /cancel/i }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /switch and generate/i }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onConfirm).toHaveBeenCalledWith({
      provider: "gemini",
      text_model: "fake-text-gemini",
      image_model: "fake-image-gemini",
    });
  });

  it("moves focus into the dialog on open and closes on Escape", () => {
    const creds: CredentialStatus[] = [
      {
        provider: "openai",
        configured: true,
        key_hint: "…1234",
        status: "valid",
        last_verified_at: null,
        last_error_code: null,
      },
      {
        provider: "gemini",
        configured: true,
        key_hint: "…5678",
        status: "valid",
        last_verified_at: null,
        last_error_code: null,
      },
    ];
    const onClose = vi.fn();
    const onConfirm = vi.fn();

    render(
      <SwitchProviderDialog
        open
        currentProvider="openai"
        output="caption_and_image"
        credentials={creds}
        models={MODELS}
        onClose={onClose}
        onConfirm={onConfirm}
      />,
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toContainElement(document.activeElement as HTMLElement);

    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
