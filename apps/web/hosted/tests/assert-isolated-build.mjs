import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import { basename, join } from "node:path";

const [build] = process.argv.slice(2);
assert(build, "Provide the hosted Next.js build directory.");

const routes = JSON.parse(await readFile(join(build, "server/app-paths-manifest.json"), "utf8"));
const routeKeys = Object.keys(routes);
assert(routeKeys.includes("/page"), "The hosted route manifest is missing its homepage.");
assert(
  !routeKeys.some((route) => /^\/(?:demo|live|live-demo|api\/live)(?:\/|$)/.test(route)),
  `The hosted build contains a demo or live-demo route: ${routeKeys.filter((r) => /^\/(?:demo|live|live-demo|api\/live)(?:\/|$)/.test(r)).join(", ")}`
);

const forbidden =
  /CIVISCOPE_DEMO_[A-Z_]+|civiscope_demo_session|\bprn_[A-Za-z0-9_-]{43}\b|DOCKER_HOST|public_web_demo\.sh|public_web_runner|HOSTED_LIVE_RUNNER_SCRIPT|HOSTED_LIVE_INVESTIGATION_ENABLED/;
for (const directory of ["server", "static"]) {
  const root = join(build, directory);
  for (const file of await readdir(root, { recursive: true })) {
    if (!file.endsWith(".js") && !file.endsWith(".json")) continue;
    assert(
      !forbidden.test(await readFile(join(root, file), "utf8")),
      `Development identity, live-demo, or Docker runner material appears in the hosted ${directory} output (${file}).`
    );
  }
}

const packaged = await readdir(join(build, "standalone"), { recursive: true }).catch((error) => {
  if (error.code === "ENOENT") return [];
  throw error;
});
assert(
  !packaged.some((file) => /^\.env(?:\.|$)/.test(basename(file))),
  "A local environment file was packaged in the hosted build."
);

console.log(
  "Hosted build excludes demo/live routes, Docker runner references, and development identity material."
);
