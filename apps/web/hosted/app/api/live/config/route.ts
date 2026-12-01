import { NextResponse } from "next/server";

import { listLiveReplays, liveInvestigationConfig } from "../../../../lib/live-config";

export const dynamic = "force-dynamic";

export async function GET() {
  const config = liveInvestigationConfig();
  if (!config) {
    return new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });
  }
  return NextResponse.json(
    {
      enabled: true,
      liveRunnerAvailable: config.runnerScript !== null,
      replays: listLiveReplays(config).map(({ id, label }) => ({ id, label })),
    },
    { headers: { "Cache-Control": "no-store" } }
  );
}
