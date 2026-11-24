import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import { basename, join } from "node:path";

const [build] = process.argv.slice(2);
assert(build, "Provide the hosted Next.js build directory.");

const routes = JSON.parse(await readFile(join(build, "server/app-paths-manifest.json"), "utf8"));
assert(Object.keys(routes).includes("/page"), "The hosted route manifest is missing its homepage.");
assert(!Object.keys(routes).some((route) => /^\/demo(?:\/|$)/.test(route)), "The hosted build contains a demo route.");

const development = /CIVISCOPE_DEMO_[A-Z_]+|civiscope_demo_session|\bprn_[A-Za-z0-9_-]{43}\b/;
for (const directory of ["server", "static"]) {
  const root = join(build, directory);
  for (const file of await readdir(root, { recursive: true })) {
    if (!file.endsWith(".js") && !file.endsWith(".json")) continue;
    assert(!development.test(await readFile(join(root, file), "utf8")),
      `Development identity material appears in the hosted ${directory} output.`);
  }
}

const packaged = await readdir(join(build, "standalone"), { recursive: true }).catch((error) => {
  if (error.code === "ENOENT") return [];
  throw error;
});
assert(!packaged.some((file) => /^\.env(?:\.|$)/.test(basename(file))),
  "A local environment file was packaged in the hosted build.");

console.log("Hosted build excludes demo routes and development identity material.");
