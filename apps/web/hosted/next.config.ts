import type { NextConfig } from "next";
import { resolve } from "node:path";

const profile = process.env.HOSTED_READER_BUILD_PROFILE ?? "reader";
if (profile !== "reader" && profile !== "synthetic") {
  throw new Error("HOSTED_READER_BUILD_PROFILE must be reader or synthetic");
}

const config: NextConfig = {
  output: "standalone",
  outputFileTracingRoot: resolve(import.meta.dirname, ".."),
  poweredByHeader: false,
  agentRules: false,
  // Next inlines this pin so a runtime setting cannot repurpose a static build.
  env: { HOSTED_NONCE_BUILD: profile === "synthetic" ? "true" : "false" },
  async headers() {
    return [{
      source: "/:path*",
      headers: [
        { key: "Cache-Control", value: "no-store" },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Content-Security-Policy", value: "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'" },
      ],
    }];
  },
};

export default config;
