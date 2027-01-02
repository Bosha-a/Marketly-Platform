// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it } from "vitest";
import { ApiRequestError } from "@/lib/errors";
import { ErrorNotice } from "./ErrorNotice";
import { Field } from "./Field";

afterEach(cleanup);

describe("Field", () => {
  it("links the label and the error to the input", () => {
    render(<Field id="email" label="Email" error="Enter a valid email address" />);
    const input = screen.getByLabelText("Email");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    const error = document.getElementById(input.getAttribute("aria-describedby")!);
    expect(error?.textContent).toBe("Enter a valid email address");
  });
});

describe("ErrorNotice", () => {
  it("shows the message, Retry and the reference", () => {
    render(
      <ErrorNotice
        error={new ApiRequestError({ code: "provider.timeout", requestId: "req-9" })}
        onRetry={() => undefined}
      />,
    );
    expect(screen.getByRole("alert").textContent).toContain("took too long");
    expect(screen.getByText("Reference: req-9")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });
});
