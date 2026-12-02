"""Local FastAPI + SSE operator desk for running and inspecting Fire Drill runs.

Start from ``apps/api``:
    uv run --with-requirements evaluation/fire_drill/requirements.txt ^
        python -m evaluation.fire_drill.server --port 8765
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.fire_drill.agent import (  # noqa: E402
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    OllamaStructuredProposer,
    check_ollama,
)
from evaluation.fire_drill.archive import MapElitesArchive  # noqa: E402
from evaluation.fire_drill.graph import has_langgraph, stream_agent_drill  # noqa: E402
from evaluation.fire_drill.oracles import ORACLE_VERSION  # noqa: E402
from evaluation.fire_drill.run import (  # noqa: E402
    AGENT_RNG_SEED,
    RESULTS_DIR,
    TEMPLATE_RNG_SEED,
    execute_drill,
    stream_template_sweep,
    verify_frozen_seeds,
)
from evaluation.fire_drill.seeds import SEEDS  # noqa: E402

VIEW_HTML = Path(__file__).resolve().parent / "view" / "index.html"


def _probe_ollama(
    base_url: str = DEFAULT_OLLAMA_URL, model: str = DEFAULT_MODEL
) -> dict[str, object]:
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/tags", timeout=1.5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        models = [str(m.get("name", "")) for m in payload.get("models", [])]
        model_ready = any(name == model or name.startswith(model.split(":")[0]) for name in models)
        return {"reachable": True, "model_ready": model_ready, "models": models}
    except Exception:
        return {"reachable": False, "model_ready": False, "models": []}


def create_app(results_dir: Path = RESULTS_DIR) -> FastAPI:
    app = FastAPI(title="Civiscope Fire Drill Desk", docs_url=None, redoc_url=None)

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        if not VIEW_HTML.exists():
            raise HTTPException(status_code=500, detail="Missing view/index.html")
        return HTMLResponse(VIEW_HTML.read_text(encoding="utf-8"))

    @app.get("/api/status")
    def status() -> JSONResponse:
        ollama = _probe_ollama()
        summary_file = results_dir / "summary.json"
        return JSONResponse(
            {
                "langgraph_available": has_langgraph(),
                "ollama": ollama,
                "default_model": DEFAULT_MODEL,
                "has_recorded_run": summary_file.exists(),
            }
        )

    @app.get("/api/latest")
    def latest() -> JSONResponse:
        summary_file = results_dir / "summary.json"
        if not summary_file.exists():
            summary = execute_drill(mode="templates", out_dir=results_dir)
            return JSONResponse(summary)
        return JSONResponse(json.loads(summary_file.read_text(encoding="utf-8")))

    @app.get("/api/stream")
    def stream(
        mode: str = Query("templates", pattern="^(templates|agent|hybrid)$"),
        budget: int = Query(24, ge=1, le=200),
        model: str = Query(DEFAULT_MODEL),
    ) -> StreamingResponse:
        def event_generator() -> Iterator[str]:
            try:
                seeds_digest = verify_frozen_seeds()
                archive = MapElitesArchive(SEEDS)
                yield _sse("started", {"mode": mode, "budget": budget, "model": model})

                if mode in ("templates", "hybrid"):
                    for ev in stream_template_sweep(archive, rng_seed=TEMPLATE_RNG_SEED):
                        yield _sse("step", ev)

                if mode in ("agent", "hybrid"):
                    if not has_langgraph():
                        raise RuntimeError(
                            "LangGraph extra is not loaded; start server with "
                            "--with-requirements evaluation/fire_drill/requirements.txt"
                        )
                    if problem := check_ollama(DEFAULT_OLLAMA_URL, model):
                        raise RuntimeError(f"Agent mode cannot start: {problem}")
                    proposer = OllamaStructuredProposer(model=model)
                    for ev in stream_agent_drill(
                        archive,
                        proposer,
                        budget=budget,
                        rng_seed=AGENT_RNG_SEED,
                        require_langgraph=True,
                    ):
                        yield _sse("step", ev)

                summary = archive.summary_dict()
                summary["provenance"] = {
                    "recorded_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "git_head": "live-session",
                    "seeds_sha256": seeds_digest,
                    "oracle_version": ORACLE_VERSION,
                    "mode": mode,
                    "budget": budget if mode != "templates" else 0,
                    "model": model if mode != "templates" else "none",
                    "langgraph": "active" if has_langgraph() else "not-installed",
                }
                yield _sse("complete", summary)
            except Exception as exc:
                yield _sse("drill_error", {"message": str(exc)})

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def _sse(event_name: str, data: dict[str, object]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
