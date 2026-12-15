// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CaptionEditor } from "./CaptionEditor";

describe("CaptionEditor", () => {
  afterEach(() => {
    cleanup();
  });

  it("sends edited caption, hides revert when equal to original, and shows 422 field error", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const onRevert = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <CaptionEditor
        caption="Original text"
        originalCaption="Original text"
        platform="instagram"
        isSaving={false}
        onSave={onSave}
        onRevert={onRevert}
      />,
    );

    expect(screen.queryByRole("button", { name: /revert/i })).not.toBeInTheDocument();

    const textarea = screen.getByLabelText(/caption/i);
    expect(textarea).toHaveAttribute("dir", "auto");
    fireEvent.change(textarea, { target: { value: "  Edited caption  " } });
    fireEvent.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() => {
      expect(onSave).toHaveBeenCalledWith("  Edited caption  ");
    });

    rerender(
      <CaptionEditor
        caption="Edited caption"
        originalCaption="Original text"
        platform="instagram"
        isSaving={false}
        fieldError="Caption exceeds 2,200 characters."
        onSave={onSave}
        onRevert={onRevert}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Caption exceeds 2,200 characters.");
    const revertBtn = screen.getByRole("button", { name: /revert/i });
    fireEvent.click(revertBtn);
    await waitFor(() => {
      expect(onRevert).toHaveBeenCalledTimes(1);
    });
  });
});
