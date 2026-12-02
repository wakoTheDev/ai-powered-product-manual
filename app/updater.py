from __future__ import annotations
import json, shutil, time
from pathlib import Path
from . import config

def current_version() -> str:
    v = config.MODEL_DIR / "VERSION"
    if v.exists(): return v.read_text(encoding="utf-8").strip()
    return "local" if config.MODEL_DIR.exists() else "none"

def _patterns():
    if config.HF_ALLOW_PATTERNS: return config.HF_ALLOW_PATTERNS
    if config.BACKEND == "gguf": return ["*Q4_K_M.gguf"]
    if config.BACKEND == "transformers": return ["*.safetensors", "*.json", "tokenizer*", "*.model"]
    return ["*Q4_K_M.gguf", "*.safetensors", "*.json", "tokenizer*", "*.model"]   # auto: whichever the repo has

def remote_sha() -> str:
    from huggingface_hub import HfApi
    return HfApi().model_info(config.HF_REPO, token=config.HF_TOKEN or None).sha

def update_available() -> tuple[bool, str]:
    sha = remote_sha()
    return (not current_version().startswith(sha[:12]), sha)

def pull(sha: str | None = None) -> str:
    """Download into models/_incoming, then swap it in as models/current (old one kept as models/previous)."""
    from huggingface_hub import snapshot_download
    sha = sha or remote_sha()
    parent = config.MODEL_DIR.parent; parent.mkdir(parents=True, exist_ok=True)
    tmp = parent / "_incoming"
    shutil.rmtree(tmp, ignore_errors=True)
    snapshot_download(config.HF_REPO, revision=sha, local_dir=str(tmp), token=config.HF_TOKEN or None,
                      allow_patterns=_patterns())
    version = f"{sha[:12]} ({time.strftime('%Y-%m-%d %H:%M')})"
    (tmp / "VERSION").write_text(version, encoding="utf-8")
    prev = parent / "previous"
    if config.MODEL_DIR.exists():
        shutil.rmtree(prev, ignore_errors=True)
        config.MODEL_DIR.rename(prev)
    tmp.rename(config.MODEL_DIR)
    return version
