import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ApiRequestError, ERROR_MESSAGES, GENERIC_MESSAGE, messageFor, unwrap } from "./errors";

function thrown(fn: () => unknown): ApiRequestError {
  try {
    fn();
  } catch (error) {
    return error as ApiRequestError;
  }
  throw new Error("expected a throw");
}

describe("unwrap", () => {
  it("returns the data of a successful result", () => {
    expect(unwrap({ data: { ok: true } })).toEqual({ ok: true });
  });

  it("keeps the code, reference, status and details of an API error", () => {
    const error = thrown(() =>
      unwrap({
        error: {
          error: {
            code: "brand_kit.name_taken",
            message: "server text",
            details: { field: "name" },
            request_id: "req-1",
          },
        },
        response: new Response(null, { status: 409 }),
      }),
    );
    expect(error).toMatchObject({
      code: "brand_kit.name_taken",
      requestId: "req-1",
      status: 409,
      details: { field: "name" },
    });
  });

  it("falls back to the response header when the body isn't an API error", () => {
    const response = new Response("bad gateway", {
      status: 502,
      headers: { "X-Request-ID": "req-2" },
    });
    expect(thrown(() => unwrap({ error: "bad gateway", response }))).toMatchObject({
      code: "internal.error",
      requestId: "req-2",
      status: 502,
    });
  });

  it("handles a missing response", () => {
    expect(thrown(() => unwrap({})).code).toBe("internal.error");
  });
});

describe("messageFor", () => {
  it("shows the generic message and the reference for an unknown code", () => {
    const error = new ApiRequestError({ code: "new.code", requestId: "req-3" });
    expect(messageFor(error)).toEqual({ message: GENERIC_MESSAGE, requestId: "req-3" });
  });

  it("never shows the text of an unexpected error", () => {
    expect(messageFor(new Error("secret stack")).message).toBe(GENERIC_MESSAGE);
  });

  it("covers every public code in the API catalog", () => {
    const source = readFileSync(
      path.resolve(__dirname, "../../../api/app/errors.py"),
      "utf-8",
    );
    const codes = [...source.matchAll(/^[A-Z_]+(?:: Final)? = "([a-z_]+(?:\.[a-z_]+)?)"$/gm)].map(
      (match) => match[1]!,
    );
    expect(codes.length).toBeGreaterThan(35);
    expect(codes.filter((code) => !(code in ERROR_MESSAGES))).toEqual([]);
  });
});
