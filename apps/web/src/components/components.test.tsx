// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React, { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiRequestError } from "@/lib/errors";
import { ConfirmDialog } from "./ConfirmDialog";
import { CopyButton } from "./CopyButton";
import { Dialog } from "./Dialog";

afterEach(cleanup);

describe("Dialog", () => {
  function Harness({ busy }: { busy: boolean }) {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button onClick={() => setOpen(true)}>Open</button>
        {open && (
          <Dialog title="Settings" busy={busy} onClose={() => setOpen(false)}>
            <button>First</button>
            <button data-autofocus>Second</button>
          </Dialog>
        )}
      </>
    );
  }
  function open(busy = false) {
    render(<Harness busy={busy} />);
    const opener = screen.getByText("Open");
    opener.focus();
    fireEvent.click(opener);
    return opener;
  }

  it("focuses the marked element, closes on Escape and returns focus", () => {
    const opener = open();
    expect(screen.getByRole("dialog", { name: "Settings" })).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByText("Second"));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("stays open on Escape while busy", () => {
    open(true);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});

describe("ConfirmDialog", () => {
  const show = (onConfirm: () => Promise<unknown>, onClose = vi.fn()) => {
    render(
      <ConfirmDialog
        title="Delete “Acme”?"
        confirmLabel="Delete"
        busyLabel="Deleting…"
        onConfirm={onConfirm}
        onClose={onClose}
      >
        <p>It can&apos;t be undone.</p>
      </ConfirmDialog>,
    );
    return onClose;
  };

  it("starts on Cancel and runs the action once for a double click", async () => {
    let finish: () => void = () => undefined;
    const onConfirm = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    const onClose = show(onConfirm);
    expect(document.activeElement?.textContent).toBe("Cancel");
    const confirm = screen.getByRole("button", { name: "Delete" });
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(onConfirm).toHaveBeenCalledTimes(1);
    finish();
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
  });

  it("stays open and shows a failure with its reference", async () => {
    const onClose = show(() =>
      Promise.reject(new ApiRequestError({ code: "internal.error", requestId: "req-1" })),
    );
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Reference: req-1")).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
    expect((screen.getByRole("button", { name: "Delete" }) as HTMLButtonElement).disabled).toBe(
      false,
    );
  });
});

describe("CopyButton", () => {
  const clipboard = (writeText: () => Promise<void>) =>
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });

  it("says when the text is copied", async () => {
    clipboard(vi.fn().mockResolvedValue(undefined));
    render(<CopyButton text="Hello" />);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeTruthy();
  });

  it("selects the text when the browser blocks copying", async () => {
    clipboard(vi.fn().mockRejectedValue(new Error("denied")));
    render(<CopyButton text="قهوة #Cairo" />);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    const field = (await screen.findByLabelText(/blocked copying/)) as HTMLTextAreaElement;
    await waitFor(() => expect(document.activeElement).toBe(field));
    expect(field.value.slice(field.selectionStart, field.selectionEnd)).toBe("قهوة #Cairo");
    expect(field.getAttribute("dir")).toBe("auto");
  });
});
