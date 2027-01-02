import { describe, expect, it } from "vitest";
import { ApiRequestError } from "./errors";
import { shouldRetry } from "./query";

describe("shouldRetry", () => {
  it("doesn't repeat a request the API refused", () => {
    expect(shouldRetry(0, new ApiRequestError({ code: "x", status: 404 }))).toBe(false);
  });

  it("repeats server and network failures twice", () => {
    const error = new ApiRequestError({ code: "internal.error", status: 503 });
    expect([0, 1, 2].map((count) => shouldRetry(count, error))).toEqual([true, true, false]);
    expect(shouldRetry(0, new Error("offline"))).toBe(true);
  });
});
