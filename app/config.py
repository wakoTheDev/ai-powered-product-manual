"""All settings come from environment variables (see .env.example)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def _load_dotenv(path: Path):
    """Tiny .env reader (works the same on Windows, macOS, Linux). Real environment variables win over the file."""
    if not path.exists(): return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line: continue
        key, _, val = line.partition("=")
        val = val.strip()
        if val[:1] in "\"'" and val[-1:] == val[:1] and len(val) > 1: val = val[1:-1]
        else: val = val.split(" #")[0].strip()                 # inline comment
        if key.strip() and key.strip() not in os.environ: os.environ[key.strip()] = val
_load_dotenv(ROOT / ".env")

def _int(name, default):
    v = os.getenv(name, "").strip()
    return int(v) if v else int(default)
def _float(name, default):
    v = os.getenv(name, "").strip()
    return float(v) if v else float(default)

MODEL_DIR   = Path(os.getenv("MODEL_DIR") or ROOT / "models" / "current")
BACKEND     = (os.getenv("BACKEND") or "auto").lower()          # auto | gguf | llamaserver | transformers | mock
DATA_DIR    = Path(os.getenv("DATA_DIR") or ROOT / "data")

# generation (greedy by default: best for factual catalogue answers)
MAX_NEW_TOKENS = _int("MAX_NEW_TOKENS", 512)
TEMPERATURE    = _float("TEMPERATURE", 0.0)
CONTEXT_TOKENS = _int("CONTEXT_TOKENS", 2048)               # the model was trained with sequences up to 2048 tokens
N_THREADS      = _int("N_THREADS", os.cpu_count() or 4)     # gguf backend (empty = all cores)
N_GPU_LAYERS   = _int("N_GPU_LAYERS", 0)                    # gguf backend; -1 = all layers on GPU
LLAMA_SERVER_URL  = (os.getenv("LLAMA_SERVER_URL") or "").strip()   # e.g. http://127.0.0.1:8081 (BACKEND=llamaserver)
LLAMA_SERVER_WAIT = _int("LLAMA_SERVER_WAIT", 180)                # seconds to wait for llama-server to finish loading

# access control (leave empty for a private/local install)
ACCESS_TOKEN = os.getenv("ACCESS_TOKEN", "")                # users must enter this code in the UI
ADMIN_TOKEN  = os.getenv("ADMIN_TOKEN", "")                 # needed for /api/admin/*  (disabled when empty)
REVIEWER_TOKEN = os.getenv("REVIEWER_TOKEN", "")            # reviewer mode: lets approved people type expected answers (disabled when empty)
RATE_LIMIT_PER_MIN = _int("RATE_LIMIT_PER_MIN", 30)
MAX_QUEUE    = _int("MAX_QUEUE", 8)                         # requests allowed to wait for the model
TRUST_PROXY  = os.getenv("TRUST_PROXY", "0") == "1"         # read client IP from X-Forwarded-For (behind Caddy/nginx)

# product-name guard: unknown product names get a fixed 'not in the catalogue' answer instead of a model guess
GUARD        = (os.getenv("GUARD") or "1") != "0"
GUARD_INDEX  = Path(os.getenv("GUARD_INDEX") or ROOT / "app" / "catalogue_index.json")

# logging for continuous improvement
LOG_CHATS    = os.getenv("LOG_CHATS", "0") == "1"           # store full conversations (off by default: privacy)

# continuous model updates from the Hugging Face Hub
HF_REPO      = os.getenv("HF_REPO", "")                     # e.g. your-name/gemma3-1b-water-assistant
HF_TOKEN     = os.getenv("HF_TOKEN", "")
AUTO_UPDATE_MINUTES = _int("AUTO_UPDATE_MINUTES", 0)        # 0 = never poll
HF_ALLOW_PATTERNS = [p.strip() for p in os.getenv("HF_ALLOW_PATTERNS", "").split(",") if p.strip()]

_sp_file = Path(os.getenv("SYSTEM_PROMPT_FILE", ROOT / "app" / "system_prompt.txt"))
# The model was fine-tuned with THIS exact prompt in front of the first user turn. Do not change it unless you retrain.
SYSTEM_PROMPT = _sp_file.read_text(encoding="utf-8").strip()
