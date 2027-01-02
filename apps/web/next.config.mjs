import {
  PHASE_DEVELOPMENT_SERVER,
  PHASE_PRODUCTION_BUILD,
  PHASE_PRODUCTION_SERVER,
} from "next/constants.js";
import { validatePublicEnv } from "./src/lib/env-schema.mjs";

const securityHeaders = [
  // Browsers ignore this over plain http, so local development is unaffected.
  { key: "Strict-Transport-Security", value: "max-age=31536000" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

/** @type {(phase: string) => import('next').NextConfig} */
export default function nextConfig(phase) {
  const isBuild = phase === PHASE_PRODUCTION_BUILD && process.argv.includes("build");
  const isStart = phase === PHASE_PRODUCTION_SERVER;
  // `next dev` validates too, so a bad setting stops the dev server at startup (FR-005).
  const isDev = phase === PHASE_DEVELOPMENT_SERVER;
  if (isBuild || isStart || isDev) {
    validatePublicEnv({
      NEXT_PUBLIC_SUPABASE_URL: process.env.NEXT_PUBLIC_SUPABASE_URL,
      NEXT_PUBLIC_SUPABASE_ANON_KEY: process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY,
      NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL,
    });
  }

  return {
    poweredByHeader: false,
    async headers() {
      return [
        {
          source: "/(.*)",
          headers: securityHeaders,
        },
      ];
    },
  };
}
