"""Copy the pinned browser suites and replace only their standalone server launchers."""

from pathlib import Path
import sys


root = Path(sys.argv[1])
for file, end, launch in (
    ("investigation-reader-regressions-browser.mjs", "const results = []", "return startPackagedServer(37650);"),
    ("two-citizen-portal-discovery-browser.mjs", "async function attachSharedRoutes", "return startPackagedServer(35550, authEmulatorOrigin);"),
    ("citizen-csp-origin.mjs", "// 1. Hosted citizen mode", "return runImage(PORT, env);"),
    ("findings-dossier-browser.mjs", "const results = []", "return startPackagedServer(38650);"),
):
    original = root / file
    source = original.read_text()
    function = "function startServer(env)" if file.startswith("citizen-csp") else "async function startHostedServer"
    start = source.index(function)
    head = source.index("{", start)
    stop = source.index(end, head)
    assert source[head:stop].strip().endswith("}")
    replacement = f"{{\n  {launch}\n}}\n\n"
    adapted = 'import { runImage, startPackagedServer } from "./packaged-runtime.mjs";\n' + source[:head] + replacement + source[stop:]
    (root / f"packaged-{file}").write_text(adapted)


# The locale suite starts its server at module level, so swap that block for the packaged image.
locale = root / "locale-switch-browser.mjs"
source = locale.read_text()
start = source.index('await cp(join(hostedRoot, ".next", "static")')
stop = source.index("});", source.index('const server = spawn("node", ["hosted/server.js"]')) + len("});")
block = source[start:stop]
assert "hosted/server.js" in block and block.count("await cp(") == 2
replacement = (
    "const port = 38600 + Math.floor(Math.random() * 1000);\n"
    "const origin = `http://127.0.0.1:${port}`;\n"
    "const server = runImage(port, {});"
)
adapted = 'import { runImage } from "./packaged-runtime.mjs";\n' + source[:start] + replacement + source[stop:]
(root / "packaged-locale-switch-browser.mjs").write_text(adapted)


# Environment the container gets: the suite's own values, minus what only applies to a local
# node process (the container keeps its PORT and HOSTNAME, and runImage mounts the catalog).
LOCAL_ONLY = ("...process.env", "PORT:", "HOSTNAME:", "NODE_ENV:", "CIVISCOPE_PUBLICATION_FILE:")


def env_entries(block):
    start = block.index("env: {") + len("env: {")
    stop = block.index("}", start)
    lines = [line.strip() for line in block[start:stop].splitlines() if line.strip()]
    kept = [line for line in lines if not line.startswith(LOCAL_ONLY)]
    assert kept and all(line.endswith(",") for line in kept), kept
    return "\n    ".join(kept)


# #201's header checks: the server block copies a local standalone build, so run the image instead.
unified = root / "unified-citizen-platform-browser.mjs"
source = unified.read_text()
start = source.index("async function startHostedServer(authEmulatorOrigin) {")
stop = source.index("async function assertResponsiveHeader", start)
block = source[start:stop]
assert 'spawn("node", ["hosted/server.js"]' in block and "HOSTED_FIREBASE_AUTH_EMULATOR_URL: authEmulatorOrigin," in block
replacement = (
    "async function startHostedServer(authEmulatorOrigin) {\n"
    "  const port = 34500 + Math.floor(Math.random() * 1000);\n"
    "  return startImageWithEnv(port, {\n"
    f"    {env_entries(block)}\n"
    "  });\n"
    "}\n\n"
)
adapted = 'import { startImageWithEnv } from "./packaged-runtime.mjs";\n' + source[:start] + replacement + source[stop:]
(root / "packaged-unified-citizen-platform-browser.mjs").write_text(adapted)


# #201's progress checks: the suite runs `next start` inside main(), swap only that process.
submission = root / "investigation-submission-browser.mjs"
source = submission.read_text()
start = source.index("  const nextProc = spawn(")
stop = source.index("  );\n", start) + len("  );\n")
block = source[start:stop]
assert '"start", "hosted"' in block and "HOSTED_WEB_ORIGIN: WEB_URL," in block
replacement = (
    "  const nextProc = runImage(WEB_PORT, {\n"
    f"    {env_entries(block)}\n"
    "  });\n"
)
adapted = 'import { runImage } from "./packaged-runtime.mjs";\n' + source[:start] + replacement + source[stop:]
(root / "packaged-investigation-submission-browser.mjs").write_text(adapted)
