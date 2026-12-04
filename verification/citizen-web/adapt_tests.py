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
