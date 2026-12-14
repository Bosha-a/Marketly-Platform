// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "@marketly/api-client";

import { ProgressPanel } from "./ProgressPanel";

type GenerationOut = components["schemas"]["GenerationOut"];

function makeGeneration(overrides: Partial<GenerationOut> = {}): GenerationOut {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    status: "queued",
    stage: null,
    platform: "instagram",
    provider: "gemini",
    text_model: "fake-text-gemini",
    image_model: "fake-image-gemini",
    error: null,
    content_id: null,
    created_at: "2026-12-14T10:00:00Z",
    started_at: null,
    finished_at: null,
    ...overrides,
  };
}

describe("ProgressPanel", () => {
  afterEach(() => {
    cleanup();
  });

  it("announces every observed stage and final status in order inside a polite live region", () => {
    const announced: string[] = [];
    const { rerender } = render(
      <ProgressPanel generation={makeGeneration({ status: "queued", stage: null })} />,
    );
    const region = screen.getByRole("status");
    expect(region).toHaveAttribute("aria-live", "polite");
    announced.push(region.textContent ?? "");

    const stages: Array<Partial<GenerationOut>> = [
      { status: "running", stage: "caption" },
      { status: "running", stage: "image" },
      { status: "running", stage: "saving" },
      { status: "succeeded", stage: null },
    ];

    for (const patch of stages) {
      rerender(<ProgressPanel generation={makeGeneration(patch)} />);
      announced.push(screen.getByRole("status").textContent ?? "");
    }

    expect(announced).toEqual([
      "Starting…",
      "Writing caption…",
      "Creating image…",
      "Saving…",
      "Done",
    ]);
  });

  it("still announces the final status when polls skip intermediate stages", () => {
    const { rerender } = render(
      <ProgressPanel generation={makeGeneration({ status: "queued", stage: null })} />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Starting…");

    rerender(
      <ProgressPanel
        generation={makeGeneration({
          status: "partially_succeeded",
          stage: null,
          content_id: "22222222-2222-2222-2222-222222222222",
        })}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Caption saved. The image failed.");

    rerender(<ProgressPanel generation={makeGeneration({ status: "canceled", stage: null })} />);
    expect(screen.getByRole("status")).toHaveTextContent("Canceled");
  });

  it("moves focus to the error heading and displays message + next step on failure", () => {
    const { rerender } = render(
      <ProgressPanel generation={makeGeneration({ status: "running", stage: "caption" })} />,
    );

    rerender(
      <ProgressPanel
        generation={makeGeneration({
          status: "failed",
          stage: null,
          error: {
            code: "provider.invalid_credentials",
            message: "Your Gemini API key didn't work.",
            details: {},
            request_id: "33333333-3333-3333-3333-333333333333",
          },
        })}
      />,
    );

    const heading = screen.getByRole("heading", { name: /generation failed/i });
    expect(document.activeElement).toBe(heading);
    expect(screen.getByRole("status")).toHaveTextContent("Your Gemini API key didn't work.");
    expect(screen.getByRole("link", { name: /api keys/i })).toHaveAttribute(
      "href",
      "/settings/api-keys",
    );
  });

  it("shows cancel button with billing note while active and timeout link to library", () => {
    const onCancel = vi.fn();
    const { rerender } = render(
      <ProgressPanel
        generation={makeGeneration({ status: "running", stage: "image" })}
        onCancel={onCancel}
      />,
    );

    expect(screen.getByText(/in-flight provider call may still be billed/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /cancel/i }));
    expect(onCancel).toHaveBeenCalledTimes(1);

    rerender(
      <ProgressPanel
        generation={makeGeneration({ status: "running", stage: "image" })}
        timedOut
      />,
    );

    expect(screen.getByRole("status")).toHaveTextContent(/taking longer than expected/i);
    expect(screen.getByRole("link", { name: /library/i })).toHaveAttribute("href", "/library");
    expect(screen.queryByRole("button", { name: /cancel/i })).not.toBeInTheDocument();
  });
});
