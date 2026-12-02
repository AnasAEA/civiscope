import { NextResponse, type NextRequest } from "next/server";

import { buildLiveCsp, liveFirebaseClientConfig } from "@/lib/live-hosted-session";

export function proxy(request: NextRequest) {
  const response = NextResponse.next();
  if (process.env.NEXT_PUBLIC_DEMO_RUNNER_ORIGIN !== "/api/live") {
    return response;
  }

  const firebase = liveFirebaseClientConfig();
  response.headers.set("Referrer-Policy", "same-origin");
  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("X-Robots-Tag", "noindex, nofollow");
  response.headers.set("Content-Security-Policy", buildLiveCsp(firebase));

  if (firebase && request.nextUrl.pathname.startsWith("/live-demo")) {
    response.headers.set("Cross-Origin-Opener-Policy", "same-origin-allow-popups");
  }
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|icon.svg).*)"],
};
