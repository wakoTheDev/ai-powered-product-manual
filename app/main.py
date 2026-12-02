import asyncio, json, re, secrets, threading, time, uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, updater
from .backends import UserFacingError, load_backend
from .guard import Guard
from .prompt import build_messages, clean

STATIC = Path(__file__).parent / "static"

def load_guard() -> Guard:
    """The index travels with the model (models/current/catalogue_index.json) if present, else the bundled one."""
    p = config.MODEL_DIR / "catalogue_index.json"
    return Guard(p if p.exists() else config.GUARD_INDEX)


class State:
    backend = None
    version = "none"
    status = "loading"            # loading | ready | no_model | error
    guard = None
    error = ""
    lock: asyncio.Lock = None     # one generation at a time (small model, shared hardware)
    waiting = 0
    hits = defaultdict(deque)
    file_lock = threading.Lock()
state = State()


def append_jsonl(name: str, obj: dict):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with state.file_lock, open(config.DATA_DIR / name, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


async def load_model():
    """(Re)load the model from MODEL_DIR without blocking the event loop."""
    loop = asyncio.get_running_loop()
    try:
        backend = await loop.run_in_executor(None, load_backend)
        state.backend, state.version, state.status, state.error = backend, updater.current_version(), "ready", ""
        state.guard = load_guard()
        print(f"[model] ready: {backend.info()} version={state.version}")
    except FileNotFoundError as e:
        state.status, state.error = "no_model", str(e); print("[model]", e)
    except Exception as e:                                    # noqa: BLE001
        state.status = "error"
        state.error = str(e) if isinstance(e, UserFacingError) else f"{type(e).__name__}: {e}"
        print("[model] failed:", state.error)


async def update_from_hub():
    loop = asyncio.get_running_loop()
    avail, sha = await loop.run_in_executor(None, updater.update_available)
    if not avail: return False
    print("[update] new model version found, downloading...")
    await loop.run_in_executor(None, updater.pull, sha)
    async with state.lock:                                    # wait for in-flight answers, then swap
        await load_model()
    return True


async def auto_update_loop():
    while True:
        await asyncio.sleep(config.AUTO_UPDATE_MINUTES * 60)
        try: await update_from_hub()
        except Exception as e: print("[update] check failed:", e)       # noqa: BLE001


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.lock = asyncio.Lock()
    state.guard = load_guard()
    async def boot():
        await load_model()
        if state.status == "no_model" and config.HF_REPO and config.BACKEND != "mock":
            try:
                await asyncio.get_running_loop().run_in_executor(None, updater.pull)
                await load_model()
            except Exception as e: state.status, state.error = "error", f"download failed: {e}"   # noqa: BLE001
    tasks = [asyncio.create_task(boot())]
    if config.HF_REPO and config.AUTO_UPDATE_MINUTES > 0:
        tasks.append(asyncio.create_task(auto_update_loop()))
    yield
    for t in tasks: t.cancel()


app = FastAPI(title="Water Products Assistant", lifespan=lifespan)


# ----------------------------------------------------------------- helpers
def client_ip(request: Request) -> str:
    if config.TRUST_PROXY and request.headers.get("x-forwarded-for"):
        return request.headers["x-forwarded-for"].split(",")[0].strip()
    return request.client.host if request.client else "unknown"

def _token(request: Request, header: str) -> str:
    auth = request.headers.get("authorization", "")
    return request.headers.get(header) or (auth[7:] if auth.lower().startswith("bearer ") else "")

def require_access(request: Request):
    if config.ACCESS_TOKEN and not secrets.compare_digest(_token(request, "x-access-token"), config.ACCESS_TOKEN):
        raise HTTPException(401, "Access code required")

def is_reviewer(request: Request) -> bool:
    return bool(config.REVIEWER_TOKEN) and secrets.compare_digest(_token(request, "x-reviewer-token"), config.REVIEWER_TOKEN)

def require_reviewer(request: Request):
    if not config.REVIEWER_TOKEN: raise HTTPException(403, "Review mode is disabled (set REVIEWER_TOKEN)")
    if not is_reviewer(request): raise HTTPException(401, "Reviewer code required")

def require_admin(request: Request):
    if not config.ADMIN_TOKEN: raise HTTPException(403, "Admin API disabled (set ADMIN_TOKEN)")
    if not secrets.compare_digest(_token(request, "x-admin-token"), config.ADMIN_TOKEN):
        raise HTTPException(401, "Bad admin token")

def rate_limit(request: Request, bucket: str = "chat", per_min: int = 0):
    limit = per_min or config.RATE_LIMIT_PER_MIN
    if limit <= 0: return
    q, now = state.hits[(bucket, client_ip(request))], time.time()
    while q and now - q[0] > 60: q.popleft()
    if len(q) >= limit: raise HTTPException(429, "Too many requests - please wait a moment")
    q.append(now)

def is_looping(text: str) -> bool:
    """Safety net for a small model that gets stuck repeating itself: the same 70 characters three times."""
    if len(text) < 300: return False
    tail = text[-70:]
    return text.count(tail) >= 3

def sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


# ----------------------------------------------------------------- schemas
class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)

class ChatRequest(BaseModel):
    messages: list[Turn] = Field(min_length=1, max_length=40)
    max_new_tokens: Optional[int] = Field(default=None, ge=16, le=1024)

class FeedbackRequest(BaseModel):
    """Public feedback: a rating and nothing else. Free text from the public is never stored."""
    rating: Literal["up", "down"]                                      # down = 'unsatisfied'
    messages: list[Turn] = Field(min_length=2, max_length=40)          # the conversation up to and including the rated answer
    conversation_id: Optional[str] = Field(default=None, max_length=64)

class ReasonRequest(BaseModel):
    reason: Literal["wrong", "not_helpful", "unclear", "other"]        # fixed choices only

class ReviewAction(BaseModel):
    action: Literal["correct", "approve", "dismiss"]
    correction: Optional[str] = Field(default=None, max_length=4000)


# ----------------------------------------------------------------- API
@app.get("/api/health")
async def health():
    return {"status": state.status, "error": state.error, "version": state.version}

@app.get("/api/info")
async def info():
    return {"status": state.status, "error": state.error, "version": state.version,
            "backend": state.backend.info() if state.backend else None,
            "auth_required": bool(config.ACCESS_TOKEN), "max_chars": 8000,
            "guard": bool(config.GUARD and state.guard and state.guard.ok),
            "review_available": bool(config.REVIEWER_TOKEN)}

@app.get("/api/session")
async def session(request: Request):
    require_access(request)
    return {"ok": True}

@app.post("/api/chat")
async def chat(req: ChatRequest, request: Request):
    require_access(request); rate_limit(request)
    if state.status != "ready":
        raise HTTPException(503, state.error or "The model is still loading - try again in a moment")
    if state.waiting >= config.MAX_QUEUE:
        raise HTTPException(503, "The assistant is busy - please try again shortly")
    max_new = min(req.max_new_tokens or config.MAX_NEW_TOKENS, config.MAX_NEW_TOKENS)
    if config.GUARD and state.guard and state.guard.ok and req.messages[-1].role == "user":
        hit = state.guard.check(clean(req.messages[-1].content))
        if hit:                                      # unknown product name: answer deterministically, never ask the model
            append_jsonl("guard.jsonl", {"ts": time.time(), "unknown": hit["unknown"], "suggested": hit["suggestions"]})
            return StreamingResponse(guard_stream(Guard.message(hit)), media_type="text/event-stream",
                                     headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    try:
        messages = build_messages(config.SYSTEM_PROMPT, [t.model_dump() for t in req.messages],
                                  config.CONTEXT_TOKENS, reserve=max_new)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return StreamingResponse(event_stream(request, req, messages, max_new), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

async def guard_stream(text: str):
    yield sse({"type": "start"})
    for word in re.findall(r"\S+\s*", text):
        yield sse({"type": "token", "text": word}); await asyncio.sleep(0.012)
    yield sse({"type": "done", "seconds": 0, "chars": len(text), "guard": True})

async def event_stream(request: Request, req: ChatRequest, messages: list[dict], max_new: int):
    cancel, loop = threading.Event(), asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    counted, acquired, fut, answer, t0 = False, False, None, [], time.time()
    try:
        ahead = state.waiting + (1 if state.lock.locked() else 0)
        state.waiting += 1; counted = True
        if ahead: yield sse({"type": "queued", "ahead": ahead})
        await state.lock.acquire(); acquired = True
        state.waiting -= 1; counted = False
        backend = state.backend
        yield sse({"type": "start"})

        def produce():
            try:
                for chunk in backend.stream(messages, max_new, config.TEMPERATURE, cancel):
                    if cancel.is_set(): break
                    loop.call_soon_threadsafe(q.put_nowait, ("t", chunk))
            except Exception as e:                                   # noqa: BLE001
                loop.call_soon_threadsafe(q.put_nowait, ("e", f"{type(e).__name__}: {e}"))
            finally:
                loop.call_soon_threadsafe(q.put_nowait, ("d", None))
        fut = loop.run_in_executor(None, produce)

        while True:
            try: kind, val = await asyncio.wait_for(q.get(), timeout=1.0)
            except asyncio.TimeoutError:
                if await request.is_disconnected(): cancel.set(); return
                continue
            if kind == "t":
                answer.append(val); yield sse({"type": "token", "text": val})
                if is_looping("".join(answer[-60:])): cancel.set(); break
            elif kind == "e": yield sse({"type": "error", "message": val}); return
            else: break
        full = "".join(answer).strip()
        if config.GUARD and state.guard and state.guard.ok and full:
            hit = state.guard.check(full)                 # the model named a product that is not in the catalogue: withdraw the answer
            if hit:
                append_jsonl("guard.jsonl", {"ts": time.time(), "source": "output", "unknown": hit["unknown"], "model": state.version})
                full = Guard.output_message(hit); answer[:] = [full]
                yield sse({"type": "replace", "text": full})
        yield sse({"type": "done", "seconds": round(time.time() - t0, 1), "chars": len(full)})
        if config.LOG_CHATS:
            append_jsonl("chats.jsonl", {"id": uuid.uuid4().hex, "ts": time.time(), "model": state.version,
                                         "messages": [t.model_dump() for t in req.messages] +
                                                     [{"role": "assistant", "content": "".join(answer).strip()}]})
    finally:
        cancel.set()
        if counted: state.waiting -= 1
        if fut is not None:
            try: await asyncio.wait_for(asyncio.shield(fut), timeout=15)
            except Exception: pass                                   # noqa: BLE001
        if acquired: state.lock.release()

@app.post("/api/feedback")
async def feedback(fb: FeedbackRequest, request: Request):
    """Production feedback: records 'satisfied' / 'unsatisfied'. Nothing typed by the public is ever stored."""
    require_access(request); rate_limit(request, "feedback", 60)
    if fb.messages[-1].role != "assistant":
        raise HTTPException(400, "the last message must be the rated assistant answer")
    fid = uuid.uuid4().hex
    append_jsonl("feedback.jsonl", {"event": "rating", "id": fid, "ts": time.time(), "model": state.version, "rating": fb.rating,
                                    "status": "unsatisfied" if fb.rating == "down" else "satisfied",
                                    "conversation_id": fb.conversation_id, "messages": [t.model_dump() for t in fb.messages]})
    return {"ok": True, "id": fid}

@app.post("/api/feedback/{fid}/reason")
async def feedback_reason(fid: str, body: ReasonRequest, request: Request):
    require_access(request); rate_limit(request, "feedback", 60)
    if not re.fullmatch(r"[0-9a-f]{32}", fid): raise HTTPException(400, "bad id")
    append_jsonl("feedback.jsonl", {"event": "reason", "id": fid, "ts": time.time(), "reason": body.reason})
    return {"ok": True}


# ----------------------------------------------------------------- reviewer mode
def read_jsonl(name: str) -> list:
    p = config.DATA_DIR / name
    if not p.exists(): return []
    with state.file_lock: lines = p.read_text(encoding="utf-8").splitlines()
    out = []
    for ln in lines:
        try: out.append(json.loads(ln))
        except ValueError: pass
    return out

def build_items() -> list:
    items = {}
    for r in read_jsonl("feedback.jsonl"):
        if r.get("event") == "reason":
            if r["id"] in items: items[r["id"]]["reason"] = r["reason"]
        elif r.get("event", "rating") == "rating" and "messages" in r:
            items[r["id"]] = {"id": r["id"], "kind": "feedback", "ts": r["ts"], "model": r.get("model"), "rating": r["rating"],
                              "status": r["status"], "reason": None, "messages": r["messages"]}
    for r in read_jsonl("chats.jsonl"):
        if "id" in r:
            items[r["id"]] = {"id": r["id"], "kind": "chat", "ts": r["ts"], "model": r.get("model"), "rating": None,
                              "status": "logged", "reason": None, "messages": r["messages"]}
    decisions = {}
    for r in read_jsonl("reviews.jsonl"): decisions[r["id"]] = r                      # the latest decision wins
    for i in items.values():
        d = decisions.get(i["id"]); i["review"] = d
        i["state"] = {"correct": "corrected", "approve": "approved", "dismiss": "dismissed"}[d["action"]] if d else "pending"
    return sorted(items.values(), key=lambda x: -x["ts"])

@app.get("/api/review/session")
async def review_session(request: Request):
    require_reviewer(request); return {"ok": True}

@app.get("/api/review/items")
async def review_items(request: Request, filter: str = "unsatisfied", limit: int = 100):
    require_reviewer(request)
    pick = {"unsatisfied": lambda i: i["state"] == "pending" and i["rating"] == "down",
            "satisfied": lambda i: i["state"] == "pending" and i["rating"] == "up",
            "conversations": lambda i: i["state"] == "pending" and i["kind"] == "chat",
            "reviewed": lambda i: i["state"] != "pending", "all": lambda i: True}.get(filter)
    if not pick: raise HTTPException(400, "unknown filter")
    items = [i for i in build_items() if pick(i)]
    return {"items": items[:max(1, min(limit, 300))], "total": len(items)}

@app.post("/api/review/{item_id}")
async def review_item(item_id: str, body: ReviewAction, request: Request):
    require_reviewer(request); rate_limit(request, "review", 120)
    if not any(i["id"] == item_id for i in build_items()): raise HTTPException(404, "item not found")
    corr = (body.correction or "").strip()
    if body.action == "correct" and not corr: raise HTTPException(400, "the expected answer is required")
    append_jsonl("reviews.jsonl", {"id": item_id, "ts": time.time(), "action": body.action,
                                   "correction": corr if body.action == "correct" else None, "reviewer": "reviewer"})
    return {"ok": True}

@app.post("/api/admin/reload")
async def admin_reload(request: Request):
    """Reload models/current (e.g. after copying a new model in by hand)."""
    require_admin(request)
    async with state.lock: await load_model()
    state.guard = load_guard()
    return {"status": state.status, "version": state.version, "error": state.error, "guard": bool(state.guard and state.guard.ok)}

@app.post("/api/admin/update")
async def admin_update(request: Request):
    """Check the Hugging Face repo and install a newer model if there is one."""
    require_admin(request)
    if not config.HF_REPO: raise HTTPException(400, "HF_REPO is not set")
    changed = await update_from_hub()
    return {"updated": changed, "status": state.status, "version": state.version}

app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
