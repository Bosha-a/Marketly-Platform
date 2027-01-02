"use client";

import React, { useEffect, useRef, useState } from "react";

/** Copies text. When the browser blocks that, it shows the text selected, ready to copy by hand. */
export function CopyButton({ text }: { text: string }) {
  const [state, setState] = useState<"idle" | "copied" | "blocked">("idle");
  const fieldRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => setState("idle"), [text]);
  useEffect(() => {
    if (state === "blocked") {
      fieldRef.current?.focus();
      fieldRef.current?.select();
    }
  }, [state]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      // Denied permission, an insecure page or an unfocused window.
      setState("blocked");
      fieldRef.current?.select();
    }
  }

  return (
    <>
      <button type="button" onClick={() => void copy()}>
        {state === "copied" ? "Copied" : "Copy"}
      </button>
      <span role="status" className="sr-only">
        {state === "copied" ? "Copied to the clipboard." : ""}
      </span>
      {state === "blocked" && (
        <div className="grid basis-full gap-1">
          <label htmlFor="copy-by-hand">Your browser blocked copying. Copy this text yourself.</label>
          <textarea ref={fieldRef} id="copy-by-hand" readOnly rows={4} dir="auto" value={text} />
        </div>
      )}
    </>
  );
}
