import { describe, expect, it } from "vitest";
import { buildCsp, createNonce } from "./csp";

const base = {
  nonce: "abc",
  apiUrl: "https://api.example.com/v1",
  supabaseUrl: "https://id.example.com",
};

describe("buildCsp", () => {
  it("allows only this site, the API and Supabase", () => {
    const csp = buildCsp({ ...base, isDev: false });
    expect(csp).toContain("connect-src 'self' https://api.example.com https://id.example.com;");
    expect(csp).toContain("img-src 'self' data: blob: https://id.example.com;");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("object-src 'none'");
  });

  it("has no unsafe script source in production", () => {
    const script = buildCsp({ ...base, isDev: false })
      .split("; ")
      .find((part) => part.startsWith("script-src"));
    expect(script).toBe("script-src 'self' 'nonce-abc' 'strict-dynamic'");
  });

  it("allows eval only in development", () => {
    expect(buildCsp({ ...base, isDev: true })).toContain("'unsafe-eval'");
  });
});

describe("createNonce", () => {
  it("is 16 random bytes, different each time", () => {
    const first = createNonce();
    expect(atob(first)).toHaveLength(16);
    expect(createNonce()).not.toBe(first);
  });
});
