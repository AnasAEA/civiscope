import { randomBytes } from "node:crypto";
import { NextResponse, type NextRequest } from "next/server";

import { syntheticCsp, syntheticSecurity } from "./lib/synthetic-security";

export function proxy(request: NextRequest) {
  const policy = syntheticSecurity();
  if (!policy) return NextResponse.next();
  if (process.env.HOSTED_NONCE_BUILD !== "true" || policy === "invalid" ||
      request.headers.get("host") !== policy.host) {
    return new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });
  }

  const nonce = randomBytes(16).toString("base64");
  const csp = syntheticCsp(policy, nonce);
  const headers = new Headers(request.headers);
  // Next reads the request policy to apply the nonce to its scripts.
  headers.set("Content-Security-Policy", csp);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  response.headers.set("Cross-Origin-Opener-Policy", "same-origin-allow-popups");
  response.headers.set("Cache-Control", "no-store");
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|healthz|readyz).*)"],
};
