import type { NextConfig } from "next";

const liveHosted = process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN === "/api/live";

const nextConfig: NextConfig = {
  ...(liveHosted ? {
    output: "standalone",
    async headers() {
      return [{
        source: "/:path*",
        headers: [
          // NOT no-referrer: under it Chromium sends `Origin: null` with the native invitation
          // form, and /api/live rejects every write without the exact origin. same-origin still
          // sends no Referer to other sites.
          { key: "Referrer-Policy", value: "same-origin" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Robots-Tag", value: "noindex, nofollow" },
          { key: "Content-Security-Policy", value: "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; connect-src 'self'; img-src 'self' data:; font-src 'self'" },
        ],
      }];
    },
  } : {}),
  poweredByHeader: false,
  // Stops `next dev` from writing a generated AGENTS.md into the repository.
  agentRules: false,
  // The dev server listens on 127.0.0.1; this keeps hot reload working via localhost too.
  allowedDevOrigins: ["localhost"],
};

export default nextConfig;
