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
