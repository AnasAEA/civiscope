import { existsSync, readdirSync, statSync } from "node:fs";
import { basename, join, resolve } from "node:path";

export type LiveReplayDescriptor = {
  id: string;
  filename: string;
  label: string;
};

export type LiveInvestigationRuntimeConfig = {
  enabled: true;
  runnerScript: string | null;
  replayDir: string | null;
};

const SAFE_REPLAY_ID_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/i;

function isSafeExecutablePath(value: string | undefined): string | null {
  if (!value) return null;
  const resolved = resolve(value);
  return existsSync(resolved) && statSync(resolved).isFile() ? resolved : null;
}

function isSafeDirectoryPath(value: string | undefined): string | null {
  if (!value) return null;
  const resolved = resolve(value);
  return existsSync(resolved) && statSync(resolved).isDirectory() ? resolved : null;
}

/**
 * Isolated live public-web investigation configuration.
 * Off by default so production reader and citizen deployments return 404 on /live and /api/live/*.
 * Never shares state, credentials, or endpoints with the production citizen store.
 */
export function liveInvestigationConfig(
  env: Record<string, string | undefined> = process.env
): LiveInvestigationRuntimeConfig | null {
  if (env.HOSTED_LIVE_INVESTIGATION_ENABLED !== "true") {
    return null;
  }
  return {
    enabled: true,
    runnerScript: isSafeExecutablePath(env.HOSTED_LIVE_RUNNER_SCRIPT),
    replayDir: isSafeDirectoryPath(env.HOSTED_LIVE_REPLAY_DIR),
  };
}

function formatReplayLabel(id: string): string {
  if (id.toLowerCase().includes("wmo")) {
    return "WMO 2024 temperature report (offline replay)";
  }
  return `${id.replaceAll(/[-_]+/g, " ")} (offline replay)`;
}

export function listLiveReplays(config: LiveInvestigationRuntimeConfig): LiveReplayDescriptor[] {
  if (!config.replayDir) return [];
  try {
    const entries = readdirSync(config.replayDir)
      .filter((name) => name.endsWith(".json"))
      .map((name) => {
        const id = basename(name, ".json");
        return { id, filename: name, label: formatReplayLabel(id) };
      })
      .filter((item) => SAFE_REPLAY_ID_RE.test(item.id));
    entries.sort((a, b) => {
      const aWmo = a.id.toLowerCase().includes("wmo") ? 0 : 1;
      const bWmo = b.id.toLowerCase().includes("wmo") ? 0 : 1;
      return aWmo - bWmo || a.id.localeCompare(b.id);
    });
    return entries;
  } catch {
    return [];
  }
}

export function resolveLiveReplayPath(
  config: LiveInvestigationRuntimeConfig,
  replayId: string
): string | null {
  if (!config.replayDir || !SAFE_REPLAY_ID_RE.test(replayId)) {
    return null;
  }
  const candidate = resolve(join(config.replayDir, `${replayId}.json`));
  const base = resolve(config.replayDir);
  if (!candidate.startsWith(`${base}/`) && candidate !== base) {
    return null;
  }
  return existsSync(candidate) && statSync(candidate).isFile() ? candidate : null;
}
