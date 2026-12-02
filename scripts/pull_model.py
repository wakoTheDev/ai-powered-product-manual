#!/usr/bin/env python3
"""Install or update the model in models/current (the old one is kept as models/previous).

  From a local folder or file (e.g. merged_model/ or a .gguf downloaded from Google Drive):
      python scripts/pull_model.py --from-dir ~/Downloads/merged_model
      python scripts/pull_model.py --from-dir ~/Downloads/gemma3-1b-water-Q4_K_M.gguf

  From the Hugging Face Hub (after PUSH_TO_HUB in the training notebook):
      python scripts/pull_model.py --hf-repo your-name/gemma3-1b-water-assistant [--token hf_...]

Add --reload-url http://localhost:8000 --admin-token SECRET to make a running server load it immediately.
"""
import argparse, os, shutil, sys, time, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-dir"); ap.add_argument("--hf-repo"); ap.add_argument("--token")
    ap.add_argument("--models-dir", default=str(Path(__file__).resolve().parent.parent / "models"))
    ap.add_argument("--reload-url"); ap.add_argument("--admin-token", default=os.getenv("ADMIN_TOKEN", ""))
    a = ap.parse_args()
    if bool(a.from_dir) == bool(a.hf_repo): ap.error("give exactly one of --from-dir or --hf-repo")

    models = Path(a.models_dir); models.mkdir(parents=True, exist_ok=True)
    current, incoming, previous = models / "current", models / "_incoming", models / "previous"
    shutil.rmtree(incoming, ignore_errors=True)

    if a.from_dir:
        src = Path(a.from_dir).expanduser()
        if not src.exists(): sys.exit(f"not found: {src}")
        incoming.mkdir()
        if src.is_file(): shutil.copy2(src, incoming / src.name)
        else:
            for item in src.iterdir():
                (shutil.copytree if item.is_dir() else shutil.copy2)(item, incoming / item.name)
        version = f"manual {time.strftime('%Y-%m-%d %H:%M')}"
    else:
        os.environ["HF_REPO"] = a.hf_repo
        if a.token: os.environ["HF_TOKEN"] = a.token
        os.environ["MODEL_DIR"] = str(current)
        from app import updater
        print("downloading from the Hugging Face Hub ...")
        version = updater.pull()                    # does its own atomic swap
        print("installed version:", version)
        return reload(a, version)

    has = any(incoming.rglob("*.gguf")) or (incoming / "config.json").exists()
    if not has: sys.exit("that folder has neither a .gguf file nor a Hugging Face model (config.json).")
    (incoming / "VERSION").write_text(version, encoding="utf-8")
    if current.exists():
        shutil.rmtree(previous, ignore_errors=True); current.rename(previous)
    incoming.rename(current)
    print("installed:", current, "|", version)
    reload(a, version)

def reload(a, version):
    if not a.reload_url: print("Restart the server (or call /api/admin/reload) to use it."); return
    req = urllib.request.Request(a.reload_url.rstrip("/") + "/api/admin/reload", method="POST", headers={"X-Admin-Token": a.admin_token})
    print("server says:", urllib.request.urlopen(req, timeout=300).read().decode())

if __name__ == "__main__":
    main()
