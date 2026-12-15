// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { formatLocalDate } from "./display";
import { DeleteContentDialog } from "./DeleteContentDialog";

describe("DeleteContentDialog", () => {
  afterEach(() => {
    cleanup();
  });

  it("names the item (platform, date, caption start), supports cancel, and confirms delete", () => {
    const onCancel = vi.fn();
    const onConfirm = vi.fn();

    render(
      <DeleteContentDialog
        open
        platform="instagram"
        createdAt="2026-12-15T10:00:00Z"
        captionPreview="Morning espresso launch in Cairo"
        isDeleting={false}
        onCancel={onCancel}
        onConfirm={onConfirm}
      />,
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(/instagram/i);
    expect(dialog).toHaveTextContent(formatLocalDate("2026-12-15T10:00:00Z"));
    expect(dialog).toHaveTextContent("Morning espresso launch in Cairo");

    fireEvent.click(screen.getByRole("button", { name: /cancel/i }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /delete/i }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("shows an error message when deletion fails", () => {
    render(
      <DeleteContentDialog
        open
        platform="linkedin"
        createdAt="2026-12-15T10:00:00Z"
        captionPreview="B2B launch"
        isDeleting={false}
        errorMessage="Delete failed. Try again."
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("Delete failed. Try again.");
  });
});
