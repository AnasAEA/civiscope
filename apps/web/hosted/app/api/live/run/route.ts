import { spawn } from "node:child_process";
import { NextResponse, type NextRequest } from "next/server";

import { parseEvidenceRequests } from "@/lib/evidence-requests";
import { parseArtifact, parseInvestigation } from "@/lib/receipt-parse";
import {
  MAX_LIVE_BUNDLE_BYTES,
  parseLiveAnalysisBundle,
  validateLiveSeedUrl,
} from "../../../../lib/live-bundle";
import { liveInvestigationConfig } from "../../../../lib/live-config";

const PARSERS = { parseArtifact, parseInvestigation, parseEvidenceRequests };

export const dynamic = "force-dynamic";

const RUNNER_TIMEOUT_MS = 60_000;
let activeRun = false;

function runProcess(
  command: string,
  args: string[],
  stdinData?: Buffer
): Promise<{ stdout: Buffer; stderr: string }> {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      stdio: ["pipe", "pipe", "pipe"],
      env: {
        NODE_ENV: process.env.NODE_ENV,
        PATH: process.env.PATH ?? "/usr/local/bin:/usr/bin:/bin",
        HOME: process.env.HOME ?? "",
        DOCKER_HOST: process.env.DOCKER_HOST ?? "",
      },
    });
    const outChunks: Buffer[] = [];
    const errChunks: Buffer[] = [];
    let outBytes = 0;
    let settled = false;

    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      child.kill("SIGKILL");
      reject(new Error("Live collection exceeded the 60-second wall timeout."));
    }, RUNNER_TIMEOUT_MS);

    child.stdout.on("data", (chunk: Buffer) => {
      outBytes += chunk.length;
      if (outBytes > MAX_LIVE_BUNDLE_BYTES) {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          child.kill("SIGKILL");
          reject(new Error("Live runner output exceeded the 8 MB limit."));
        }
        return;
      }
      outChunks.push(chunk);
    });

    child.stderr.on("data", (chunk: Buffer) => {
      if (errChunks.length < 32) errChunks.push(chunk);
    });

    child.on("error", (err) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(err);
    });

    child.on("close", (code) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      const stderr = Buffer.concat(errChunks).toString("utf8").trim();
      if (code !== 0) {
        reject(new Error(stderr || `Live runner exited with status ${code ?? "unknown"}.`));
        return;
      }
      resolve({ stdout: Buffer.concat(outChunks), stderr });
    });

    if (stdinData) {
      child.stdin.end(stdinData);
    } else {
      child.stdin.end();
    }
  });
}

export async function POST(request: NextRequest) {
  const config = liveInvestigationConfig();
  if (!config) {
    return new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });
  }
  if (!config.runnerScript) {
    return NextResponse.json(
      {
        error:
          "Live Docker collector is not configured on this host. Use an explicitly labelled offline replay bundle instead.",
      },
      { status: 503, headers: { "Cache-Control": "no-store" } }
    );
  }
  if (activeRun) {
    return NextResponse.json(
      { error: "Another live investigation is currently running. Wait for it to finish." },
      { status: 429, headers: { "Cache-Control": "no-store" } }
    );
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json(
      { error: "Invalid JSON request body." },
      { status: 400, headers: { "Cache-Control": "no-store" } }
    );
  }
  const rawUrl =
    typeof body === "object" && body !== null && "url" in body && typeof body.url === "string"
      ? body.url
      : "";
  const validated = validateLiveSeedUrl(rawUrl);
  if (!validated.ok) {
    return NextResponse.json(
      { error: validated.error },
      { status: 400, headers: { "Cache-Control": "no-store" } }
    );
  }

  activeRun = true;
  try {
    const collected = await runProcess("/bin/sh", [config.runnerScript, "collect", validated.url]);
    const analyzed = await runProcess(
      "/bin/sh",
      [config.runnerScript, "analyze"],
      collected.stdout
    );
    const parsedJson: unknown = JSON.parse(analyzed.stdout.toString("utf8"));
    if (!parseLiveAnalysisBundle(parsedJson, PARSERS)) {
      return NextResponse.json(
        { error: "Live analysis runner returned an invalid format-1 bundle." },
        { status: 502, headers: { "Cache-Control": "no-store" } }
      );
    }
    return NextResponse.json(
      { mode: "live_acquisition", bundle: parsedJson },
      { headers: { "Cache-Control": "no-store" } }
    );
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Live collection failed before analysis completed.";
    return NextResponse.json(
      { error: message },
      { status: 502, headers: { "Cache-Control": "no-store" } }
    );
  } finally {
    activeRun = false;
  }
}
