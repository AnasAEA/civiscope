import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // Stops `next dev` from writing a generated AGENTS.md into the repository.
  agentRules: false,
  // The dev server listens on 127.0.0.1; this keeps hot reload working via localhost too.
  allowedDevOrigins: ["localhost"],
};

export default nextConfig;
