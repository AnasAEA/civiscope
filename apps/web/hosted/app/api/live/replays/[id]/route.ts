import { readFile, stat } from "node:fs/promises";
import { NextResponse } from "next/server";

import { parseEvidenceRequests } from "@/lib/evidence-requests";
import { parseArtifact, parseInvestigation } from "@/lib/receipt-parse";
import { MAX_LIVE_BUNDLE_BYTES, parseLiveAnalysisBundle } from "../../../../../lib/live-bundle";
import { liveInvestigationConfig, resolveLiveReplayPath } from "../../../../../lib/live-config";

const PARSERS = { parseArtifact, parseInvestigation, parseEvidenceRequests };

export const dynamic = "force-dynamic";

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const config = liveInvestigationConfig();
  if (!config) {
    return new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });
  }
  const { id } = await context.params;
  const filePath = resolveLiveReplayPath(config, id);
  if (!filePath) {
    return NextResponse.json(
      { error: "Offline replay bundle not found." },
      { status: 404, headers: { "Cache-Control": "no-store" } }
    );
  }
  try {
    const info = await stat(filePath);
    if (info.size > MAX_LIVE_BUNDLE_BYTES) {
      return NextResponse.json(
        { error: "Replay bundle exceeds the 8 MB limit." },
        { status: 413, headers: { "Cache-Control": "no-store" } }
      );
    }
    const raw: unknown = JSON.parse(await readFile(filePath, "utf8"));
    if (!parseLiveAnalysisBundle(raw, PARSERS)) {
      return NextResponse.json(
        { error: "Replay bundle is not a valid format-1 analysis payload." },
        { status: 422, headers: { "Cache-Control": "no-store" } }
      );
    }
    return NextResponse.json(
      { mode: "offline_replay", replayId: id, bundle: raw },
      { headers: { "Cache-Control": "no-store" } }
    );
  } catch {
    return NextResponse.json(
      { error: "Could not read offline replay bundle." },
      { status: 500, headers: { "Cache-Control": "no-store" } }
    );
  }
}
