import json, threading, time, re
from pathlib import Path
from typing import Iterator

from . import config
from .prompt import render


class UserFacingError(Exception):
    """An error whose message is meant to be shown to the person running the server (in the page banner)."""


class Backend:
    name = "base"
    def info(self) -> dict: return {"backend": self.name}
    def stream(self, messages, max_new_tokens, temperature, cancel: threading.Event) -> Iterator[str]:
        raise NotImplementedError


class MockBackend(Backend):
    """No model needed - for UI development and tests."""
    name = "mock"
    def stream(self, messages, max_new_tokens, temperature, cancel):
        last = messages[-1]["content"].split("\n\n")[-1]
        if re.search(r"price|stock|zx-?9000", last, re.I):
            text = ("I don't have pricing, stock levels or that item in the product catalogue I was trained on. "
                    "Please contact the sales team for current prices and availability.")
        else:
            text = ("(demo mode - no model loaded) You asked: " + last + "\n\n"
                    "- This is a placeholder answer.\n- Put a model in `models/current` to get real answers.\n\n"
                    "| Item | Value |\n|---|---|\n| Example | 123 |")
        for word in re.findall(r"\S+\s*|\n", text):
            if cancel.is_set(): return
            time.sleep(0.02)
            yield word


class GGUFBackend(Backend):
    """llama.cpp via llama-cpp-python: fast on CPU, small (Q4_K_M ~0.8 GB)."""
    name = "gguf"
    def __init__(self, path: Path):
        from llama_cpp import Llama
        self.path = path
        self.llm = Llama(model_path=str(path), n_ctx=config.CONTEXT_TOKENS + config.MAX_NEW_TOKENS,
                         n_threads=config.N_THREADS, n_gpu_layers=config.N_GPU_LAYERS, verbose=False)
    def info(self): return {"backend": self.name, "file": self.path.name, "device": "gpu" if config.N_GPU_LAYERS else "cpu"}
    def stream(self, messages, max_new_tokens, temperature, cancel):
        prompt = render(messages, bos=False)            # llama.cpp adds <bos> itself
        for out in self.llm.create_completion(prompt, max_tokens=max_new_tokens, temperature=temperature,
                                              stream=True, stop=["<end_of_turn>"]):
            if cancel.is_set(): return
            yield out["choices"][0]["text"]


class LlamaServerBackend(Backend):
    """Talks to the official llama.cpp `llama-server` program over HTTP. Needs no Python compiler or wheel and works on
    older CPUs: start llama-server separately (run_with_llama_server.bat) and set BACKEND=llamaserver."""
    name = "llamaserver"
    def __init__(self, url: str):
        import urllib.request
        self.url = url.rstrip("/")
        deadline, last = time.time() + config.LLAMA_SERVER_WAIT, None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(self.url + "/health", timeout=3) as r:
                    if r.status == 200: return
            except Exception as e:                                  # noqa: BLE001  (503 while the model is still loading)
                last = e
            time.sleep(1.5)
        raise UserFacingError(f"llama-server is not answering at {self.url} ({last}). Start it first "
                              f"(run_with_llama_server.bat) and check the address in LLAMA_SERVER_URL.")
    def info(self): return {"backend": self.name, "url": self.url}
    def stream(self, messages, max_new_tokens, temperature, cancel):
        import http.client, urllib.parse
        u = urllib.parse.urlparse(self.url)
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=600)
        body = json.dumps({"prompt": render(messages, bos=False), "n_predict": max_new_tokens, "temperature": temperature,
                           "stream": True, "stop": ["<end_of_turn>"], "cache_prompt": True})
        try:
            conn.request("POST", "/completion", body, {"Content-Type": "application/json"})
            resp = conn.getresponse()
            if resp.status != 200: raise RuntimeError(f"llama-server returned HTTP {resp.status}")
            for raw in resp:
                if cancel.is_set(): break
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data:"): continue
                d = json.loads(line[5:].strip())
                if d.get("content"): yield d["content"]
                if d.get("stop"): break
        finally:
            conn.close()                                            # closing the connection makes llama-server stop generating


class TransformersBackend(Backend):
    """Plain Hugging Face model (the merged_model folder). Uses the GPU if there is one."""
    name = "transformers"
    def __init__(self, path: Path):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch = torch
        self.path = path
        cuda = torch.cuda.is_available()
        self.device = "cuda" if cuda else "cpu"
        # bf16 only on Ampere+; fp32 elsewhere (Gemma can overflow in fp16)
        dtype = torch.bfloat16 if (cuda and torch.cuda.get_device_capability()[0] >= 8) else torch.float32
        self.tok = AutoTokenizer.from_pretrained(str(path))
        self.model = AutoModelForCausalLM.from_pretrained(str(path), torch_dtype=dtype).to(self.device).eval()
        self.eos = [self.tok.eos_token_id, self.tok.convert_tokens_to_ids("<end_of_turn>")]
    def info(self): return {"backend": self.name, "device": self.device}
    def stream(self, messages, max_new_tokens, temperature, cancel):
        from transformers import TextIteratorStreamer, StoppingCriteria, StoppingCriteriaList
        torch = self.torch
        class Cancel(StoppingCriteria):
            def __call__(s, input_ids, scores, **kw):
                return torch.full((input_ids.shape[0],), cancel.is_set(), dtype=torch.bool, device=input_ids.device)
        enc = self.tok(render(messages, bos=True), add_special_tokens=False, return_tensors="pt").to(self.device)
        streamer = TextIteratorStreamer(self.tok, skip_prompt=True, skip_special_tokens=True)
        kw = dict(**enc, max_new_tokens=max_new_tokens, streamer=streamer, eos_token_id=self.eos,
                  pad_token_id=self.tok.pad_token_id, stopping_criteria=StoppingCriteriaList([Cancel()]),
                  do_sample=temperature > 0)
        if temperature > 0: kw["temperature"] = temperature
        def run():
            try:
                with torch.no_grad(): self.model.generate(**kw)
            except Exception:
                streamer.end(); raise
        t = threading.Thread(target=run, daemon=True); t.start()
        for chunk in streamer:
            yield chunk
        t.join()


def find_gguf(model_dir: Path):
    files = sorted(model_dir.rglob("*.gguf")) if model_dir.exists() else []
    for pref in ("Q4_K_M", "Q8_0"):
        for f in files:
            if pref in f.name: return f
    return files[0] if files else None


_ILLEGAL = ("0xc000001d", "-1073741795", "illegal instruction")

def load_backend() -> Backend:
    kind, d = config.BACKEND, config.MODEL_DIR
    if kind == "mock": return MockBackend()
    if kind == "llamaserver" or (kind == "auto" and config.LLAMA_SERVER_URL):
        return LlamaServerBackend(config.LLAMA_SERVER_URL or "http://127.0.0.1:8081")
    gguf = find_gguf(d)
    has_hf = (d / "config.json").exists()
    if kind == "auto":
        kind = "gguf" if gguf else "transformers" if has_hf else ""
    if kind == "gguf" and gguf:
        try:
            return GGUFBackend(gguf)
        except OSError as e:
            if any(s in str(e).lower() for s in _ILLEGAL):
                raise UserFacingError(
                    "The llama.cpp engine inside the Python package uses CPU instructions this processor does not have "
                    "(Windows error 0xC000001D). Use the official llama-server instead: run scripts\\get_llama_server.ps1 once, "
                    "then start the app with run_with_llama_server.bat. (Alternative: run_local.bat hf with the merged model.)") from e
            raise
    if kind == "transformers" and has_hf: return TransformersBackend(d)
    raise FileNotFoundError(
        f"No usable model in {d} for BACKEND={config.BACKEND!r}. Put a .gguf file or the merged_model folder there "
        f"(see README), or set BACKEND=mock to try the interface without a model.")
