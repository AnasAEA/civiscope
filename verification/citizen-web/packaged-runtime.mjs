import { spawn, spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";

export function runImage(port, overrides) {
  const name = `citizen-web-check-${randomUUID()}`;
  const env = {
    CIVISCOPE_PUBLICATION_FILE: "/tmp/check-catalog.json",
    ...overrides,
  };
  const child = spawn("docker", [
    "run", "--rm", "--name", name,
    "--publish", `127.0.0.1:${port}:8080`,
    "--mount", `type=bind,src=${process.env.PACKAGED_CATALOG},dst=/tmp/check-catalog.json,readonly`,
    ...Object.entries(env).flatMap(([key, value]) => ["--env", `${key}=${value}`]),
    process.env.PACKAGED_IMAGE,
  ], { stdio: ["ignore", "pipe", "pipe"] });
  return {
    stderr: child.stderr,
    get exitCode() { return child.exitCode; },
    kill() {
      spawnSync("docker", ["rm", "--force", name], { stdio: "ignore" });
    },
  };
}

export async function startPackagedServer(port, authEmulatorOrigin = "http://127.0.0.1:9099") {
  const child = runImage(port, {
    HOSTED_CITIZEN_ENABLED: "true",
    HOSTED_PASSWORD_AUTH_ENABLED: "true",
    HOSTED_CITIZEN_WRITES_ENABLED: "true",
    HOSTED_FIREBASE_PROJECT_ID: "demo-civiscope",
    HOSTED_FIREBASE_WEB_API_KEY: "demo-civiscope-test-key",
    HOSTED_FIREBASE_AUTH_DOMAIN: "demo-civiscope.firebaseapp.com",
    HOSTED_FIREBASE_AUTH_EMULATOR_URL: authEmulatorOrigin,
    HOSTED_CITIZEN_DEV_API_ORIGIN: "http://127.0.0.1:8788",
    HOSTED_LIVE_DEV_GATEWAY_ORIGIN: "http://127.0.0.1:8787",
  });
  let errors = "";
  child.stderr.on("data", (data) => { errors += data; });
  const origin = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 60 && child.exitCode === null; attempt++) {
    try {
      const health = await fetch(`${origin}/healthz`);
      if (health.ok) return { child, origin };
    } catch {
      // Docker is still starting the server.
    }
    await delay(250);
  }
  child.kill();
  throw new Error(`Packaged hosted server did not start: ${errors}`);
}

// Same health wait as startPackagedServer, but with the suite's own environment.
export async function startImageWithEnv(port, env) {
  const child = runImage(port, env);
  let errors = "";
  child.stderr.on("data", (data) => { errors += data; });
  const origin = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 60 && child.exitCode === null; attempt++) {
    try {
      const health = await fetch(`${origin}/healthz`);
      if (health.ok) return { child, origin };
    } catch {
      // Docker is still starting the server.
    }
    await delay(250);
  }
  child.kill();
  throw new Error(`Packaged hosted server did not start: ${errors}`);
}
