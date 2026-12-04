"""Runtime, GPU memory, Hugging Face download reliability, and holdout-quarantine helpers.

Import this module first in any evaluation notebook (local RTX 4060 or Google Colab L4/A100)
so Hugging Face Xet transport is disabled before ``huggingface_hub`` or ``transformers`` loads.
"""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

# Disable the hf-xet transport (it stalls on Windows) and noisy warnings BEFORE importing
# huggingface_hub / transformers.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_ENABLE_HF_TRANSFER", "0")

import torch

warnings.filterwarnings("ignore", message="IProgress not found")


@dataclass(frozen=True)
class RuntimeEnv:
    """Resolved execution environment for local .venv or Google Colab runtimes."""

    in_colab: bool
    repo_root: Path
    eval_dir: Path
    data_dir: Path
    artifacts_dir: Path
    generated_bench_dir: Path
    device: str
    dtype: torch.dtype
    gpu_name: str
    total_vram_mib: float


def assert_not_holdout(name_or_path: str | Path) -> None:
    """Enforce a hard programmatic quarantine on the held-out ``ville_a`` split."""
    if "ville_a" in str(name_or_path).lower():
        raise ValueError(
            f"HoldoutQuarantineError: '{name_or_path}' touches the quarantined holdout split "
            "'ville_a'."
        )


def resolve_repo_root(
    *,
    repo_url: str = "https://github.com/AnasAEA/civiscope.git",
    branch: str = "main",
) -> tuple[Path, bool]:
    """Locate the Civiscope repository root locally, or clone it on Google Colab."""
    in_colab = "google.colab" in sys.modules
    if in_colab:
        repo_dir = Path("/content/civiscope")
        if not repo_dir.exists():
            subprocess.run(["git", "clone", "-b", branch, repo_url, str(repo_dir)], check=True)
        return repo_dir, True

    cur = Path.cwd().resolve()
    while not (cur / "apps" / "api" / "src" / "civiscope_api").exists() and cur.parent != cur:
        cur = cur.parent
    if not (cur / "apps" / "api" / "src" / "civiscope_api").exists():
        raise FileNotFoundError(f"Could not locate Civiscope repo root from {Path.cwd()}.")
    return cur, False


def configure_runtime(
    *,
    repo_url: str = "https://github.com/AnasAEA/civiscope.git",
    branch: str = "main",
) -> RuntimeEnv:
    """Initialize Python path, HF HTTPS download guard, GPU precision, and artifact directories."""
    repo_root, in_colab = resolve_repo_root(repo_url=repo_url, branch=branch)
    api_src = repo_root / "apps" / "api" / "src"
    if str(api_src) not in sys.path:
        sys.path.insert(0, str(api_src))

    # Enforce HF_HUB_DISABLE_XET even if huggingface_hub was imported prior to this call.
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    try:
        import huggingface_hub.constants as hf_const

        hf_const.HF_HUB_DISABLE_XET = True
    except ImportError:
        pass

    # Silence benign tqdm ipywidgets warning when running inside plain VS Code .venv kernels.
    warnings.filterwarnings("ignore", message="IProgress not found")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda":
        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        props = torch.cuda.get_device_properties(0)
        gpu_name = f"{torch.cuda.get_device_name(0)} (sm_{props.major}{props.minor})"
        total_vram_mib = round(props.total_memory / (1024**2), 1)
    else:
        dtype = torch.float32
        gpu_name = "CPU"
        total_vram_mib = 0.0

    eval_dir = repo_root / "apps" / "api" / "evaluation"
    artifacts_dir = eval_dir / "artifacts"
    generated_bench_dir = eval_dir / "generated_benchmark_20_families"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    return RuntimeEnv(
        in_colab=in_colab,
        repo_root=repo_root,
        eval_dir=eval_dir,
        data_dir=repo_root / "data" / "synthetic",
        artifacts_dir=artifacts_dir,
        generated_bench_dir=generated_bench_dir,
        device=device,
        dtype=dtype,
        gpu_name=gpu_name,
        total_vram_mib=total_vram_mib,
    )


def release_gpu_memory(device: str = "cuda") -> None:
    """Force deterministic Python GC + CUDA cache flush between heavy models."""
    gc.collect()
    if device == "cuda" and torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.empty_cache()


def _cleanup_stale_hf_locks(repo_id: str, max_age_seconds: float = 30.0) -> int:
    """Remove leftover ``.lock`` files from previously interrupted downloads for ``repo_id``."""
    cache_hub = Path.home() / ".cache" / "huggingface" / "hub"
    repo_dir = cache_hub / f"models--{repo_id.replace('/', '--')}"
    locks_dir = cache_hub / ".locks" / f"models--{repo_id.replace('/', '--')}"
    removed = 0
    now = time.time()
    for base in (repo_dir, locks_dir):
        if not base.exists():
            continue
        for p in base.rglob("*.lock"):
            try:
                if now - p.stat().st_mtime > max_age_seconds:
                    p.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                pass
    return removed


def ensure_model_cached(
    repo_id: str,
    *,
    revision: str | None = None,
    allow_patterns: list[str] | None = None,
    ignore_patterns: list[str] | None = None,
) -> Path:
    """Ensure a Hugging Face model snapshot is present locally via reliable plain HTTPS.

    Checks the local cache first (zero network latency on cache hit). If weights must be
    downloaded, cleans stale lock files from any prior interrupted run, disables ``hf-xet``,
    and prints clear plain-text download status instead of hanging silently.
    """
    import huggingface_hub.constants as hf_const
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError
    from tqdm import tqdm as std_tqdm

    os.environ["HF_HUB_DISABLE_XET"] = "1"
    hf_const.HF_HUB_DISABLE_XET = True

    default_ignore = ignore_patterns or [
        "*.msgpack",
        "*.h5",
        "*.ot",
        "onnx/*",
        "flax_model*",
        "tf_model*",
    ]

    # 1. Fast offline check: avoid any network call when the snapshot is already complete.
    # Try ignoring duplicate `.bin` weights first so repos cached with `.safetensors` hit cache
    # immediately, without `IncompleteSnapshotError` complaining about an unneeded
    # `pytorch_model.bin`.
    for candidate_ignore in ([*default_ignore, "*.bin"], default_ignore):
        try:
            local_dir = snapshot_download(
                repo_id=repo_id,
                revision=revision,
                local_files_only=True,
                allow_patterns=allow_patterns,
                ignore_patterns=candidate_ignore,
            )
            snap = Path(local_dir)
            has_weights = any(snap.glob("*.safetensors")) or any(snap.glob("*.bin"))
            if has_weights:
                print(f"  [cache hit] {repo_id}")
                return snap
        except LocalEntryNotFoundError:
            pass

    # 2. Avoid downloading duplicate PyTorch .bin weights if the repo ships .safetensors.
    effective_ignore = list(default_ignore)
    try:
        from huggingface_hub import HfApi

        repo_files = HfApi().list_repo_files(repo_id=repo_id, revision=revision)
        if any(f.endswith(".safetensors") for f in repo_files):
            effective_ignore.append("*.bin")
    except Exception:
        pass

    # 3. Clean stale lock files and download over plain HTTPS with visible console progress.
    removed = _cleanup_stale_hf_locks(repo_id)
    if removed:
        print(f"  [cleanup] Removed {removed} stale HF lock file(s) for {repo_id}")

    print(f"  [downloading via HTTPS] {repo_id} (hf-xet disabled)...")
    t0 = time.perf_counter()
    local_dir = snapshot_download(
        repo_id=repo_id,
        revision=revision,
        local_files_only=False,
        allow_patterns=allow_patterns,
        ignore_patterns=effective_ignore,
        tqdm_class=std_tqdm,
        max_workers=2,
    )
    elapsed = time.perf_counter() - t0
    print(f"  [downloaded] {repo_id} in {elapsed:.1f}s")
    return Path(local_dir)
