# Water Products Assistant

A chat web app for your fine-tuned Gemma 3 model: streaming answers, saved conversations, light/dark theme, mobile friendly,
👍/👎 feedback that feeds the next training round, optional access code, and hot-swappable model updates.

```
browser  ──►  FastAPI server (app/)  ──►  model (models/current)   GGUF via llama.cpp (CPU)  or  Hugging Face model (CPU/GPU)
              • adds the training system prompt server-side
              • streams tokens, 1 answer at a time, queue + rate limit
              • /api/feedback → data/feedback.jsonl → scripts/export_training_data.py → next fine-tune
```

> **Status:** the server, UI logic, prompt format, access control, streaming, feedback export and model-install script were tested here
> with a mock model. The real model backends (llama.cpp / transformers) and the Hugging Face Hub update path could not be run in
> the build environment — run the 2-minute check in step 2 on your machine first.

---
## 1. Get the model out of Google Drive
Download **one** of these from `Drive/gemma3_water_ft/`:

| Option | What | Size | Best for |
|---|---|---|---|
| **A. GGUF** (recommended) | `gguf/gemma3-1b-water-Q4_K_M.gguf` (notebook section 10) | ~0.8 GB | laptops, CPU-only servers, cheap hosting |
| **B. Merged model** | the whole `merged_model/` folder (notebook section 9) | ~2 GB | machines with an NVIDIA GPU |

If you have not made the GGUF yet, run section 10 of the notebook (it only needs the merged model). Then install it:

```bash
python scripts/pull_model.py --from-dir "/path/to/gemma3-1b-water-Q4_K_M.gguf"     # or the merged_model folder
```
This puts it in `models/current/` (the previous one is kept in `models/previous/`).

## 2. Run it locally (2 minutes)
```bash
./run_local.sh            # macOS / Linux      (GGUF backend)
run_local.bat             # Windows
./run_local.sh hf         # use the merged Hugging Face model instead (install a CUDA torch first for a GPU)
```
On Windows: install Python 3.11 or 3.12 first (python.org, tick *Add python.exe to PATH*), then double-click `run_local.bat`. Settings in a `.env` file (copy `.env.example`) are read automatically.

Open **http://localhost:8000**. The header shows `online · model <version>` once loaded. No model yet? Run with `BACKEND=mock` to see the interface.

**Older CPUs / error 0xC000001D on Windows:** use the official llama.cpp server instead of the Python package. Run once
`powershell -ExecutionPolicy Bypass -File scripts\get_llama_server.ps1` (downloads `llama-server.exe` into `llama-server\`), then
double-click `run_with_llama_server.bat`. It starts llama-server in its own window and the app in another (`BACKEND=llamaserver`).

**Quick check:** ask *“What is the price of the Dayliff ZX-9000?”* – it must say it is not in the catalogue and refer you to sales.
Then ask a spec you know (e.g. *“What is the width of the Dayliff DG12000DSM?”*). If answers look garbled, the system prompt or
model files are wrong (see Troubleshooting).

## 3. Put it online ("virtual" hosting)
**Set `ACCESS_TOKEN` in `.env` before exposing it** – anyone with the link can otherwise use your server.

**A. Temporary link to your local machine** (demos, field trials): keep step 2 running and, in another terminal,
`cloudflared tunnel --url http://localhost:8000` (free; prints an https link). Stops when you close it.

**B. Always-on server (any VPS / cloud VM, 2+ vCPU, 4 GB RAM is enough for the GGUF model):**
```bash
cp .env.example .env            # set ACCESS_TOKEN, ADMIN_TOKEN, TRUST_PROXY=1
python scripts/pull_model.py --from-dir <gguf file>      # or use HF_REPO below
DOMAIN=assistant.yourcompany.com docker compose --profile https up -d --build
```
Caddy obtains the HTTPS certificate automatically (point the domain's DNS at the server first). Without a domain: `docker compose up -d`
and use `http://<server-ip>:8000`. For the merged HF model use `BACKEND_BUILD=transformers docker compose up -d --build`.

**C. Hugging Face Space (Docker, free CPU tier):** create a *Docker* Space, upload this folder, add secrets `HF_REPO`, `HF_TOKEN`,
`ACCESS_TOKEN`, `ADMIN_TOKEN`, and variables `BACKEND=gguf`, `PORT=7860`, `AUTO_UPDATE_MINUTES=30`. The model is downloaded at start-up.
Space disks are temporary, so feedback in `data/` is lost on restart – prefer B if you want to keep it.

## 4. Feedback, review and continuous updates
**Two modes, so nobody can feed the model wrong information:**

| | Production (everyone) | Reviewer mode |
|---|---|---|
| 👍 / 👎 | Yes. 👎 is stored as **unsatisfied**, with an optional *fixed* reason (incorrect information / not helpful / unclear / other) | Same |
| Typing an expected answer | **Not possible.** The server never stores free text from the public | Yes: after 👎 a text box appears |
| Review queue | No | Yes: see everything, write corrections, approve or dismiss |
| Becomes training data | **Never automatically** | Only after a reviewer corrects or approves it |

* Enable reviewer mode by setting `REVIEWER_TOKEN` in `.env` (a long random code). Reviewers click **🔒 Reviewer** in the sidebar and enter it; it is kept only for that browser tab. With no `REVIEWER_TOKEN` set, nobody can write corrections.
* **📋 Review queue** (reviewers only) has four tabs: *Unsatisfied*, *Satisfied*, *Logged conversations* (needs `LOG_CHATS=1`) and *Reviewed*. For each item: **Save correction** (expected answer), **Answer is correct**, or **Dismiss**.
* Data files in `data/`: `feedback.jsonl` (ratings), `chats.jsonl` (if enabled), `reviews.jsonl` (reviewer decisions).

**The improvement loop**
1. People use the app and rate answers; reviewers work through the queue.
2. `python scripts/export_training_data.py` writes `data/new_train.jsonl` (only reviewer-**corrected** or reviewer-**approved** items, in your training format) and `data/review_needed.jsonl` (unsatisfied answers nobody has reviewed yet). Spot-check the file before training.
3. Append it to your newest training file, retrain with warm start, run the merge notebook, and check the decline test and known-facts score.
4. Publish: set `PUSH_TO_HUB=True` in the notebook, then the server updates itself (`HF_REPO`, `AUTO_UPDATE_MINUTES`), or call `/api/admin/update`, or install files by hand with `pull_model.py`.
5. Roll back by swapping `models/previous` and `models/current` and calling `/api/admin/reload`.
6. Never release a new model whose decline test is below your threshold (suggested: at least 95% with no invented numbers).

## 5. The product-name guard (stops invented specs)
Small models invent specifications for products they do not know. The app therefore checks the product names in each question
against `app/catalogue_index.json` (built from your training data). If a question names something that looks like a product but is
not in the catalogue (e.g. *Dayliff GSJ100/100*), the app answers with a fixed "not in the catalogue" message, suggests close matches
("Did you mean DG8000DT?") and never asks the model. Measured on the decline test: 92% of invented products caught (83 of 90), 0 of 15
real-product price questions blocked, 1 in 10,000 real catalogue questions blocked. It does not catch invented names with no model number and no brand word (e.g. *FlowFlo 1500*); the model's own training covers some of those.
* Rebuild the index whenever the catalogue changes: `python scripts/build_catalogue_index.py train_final_v3.jsonl --raw <pump text file>`, then call `/api/admin/reload`.
* `data/guard.jsonl` lists the unknown names people asked about: a useful signal of products customers want that are missing from the catalogue.
* Switch off with `GUARD=0`.

## 6. Things you should know
* **The model can still be wrong** (about 1 in 10 trained facts in our tests). The UI says so; for anything safety- or money-relevant, verify against the catalogue.
* The **system prompt** (`app/system_prompt.txt`) is the exact text the model was trained with. Don't edit it unless you retrain.
* **Privacy:** only feedback is stored by default. `LOG_CHATS=1` stores every conversation – tell users if you enable it. Conversation history in the browser stays on that device.
* One answer is generated at a time (small model, shared hardware); others queue (`MAX_QUEUE`) and see their place in line. For many simultaneous users, run more instances or use a GPU.
* The model has no memory beyond the chat window (last ~2,000 tokens are kept).

## 7. Settings (`.env`)
See `.env.example` – every option is commented. Most useful: `ACCESS_TOKEN`, `ADMIN_TOKEN`, `HF_REPO`, `AUTO_UPDATE_MINUTES`, `RATE_LIMIT_PER_MIN`, `N_THREADS`.

## Troubleshooting
| Problem | Fix |
|---|---|
| Windows error `0xC000001D` / "illegal instruction" when the model loads | The Python llama.cpp package needs CPU features your processor lacks. Run `powershell -ExecutionPolicy Bypass -File scripts\get_llama_server.ps1` once, then use **`run_with_llama_server.bat`** (official llama-server). Or use `run_local.bat hf` with the merged model. |
| `unknown model architecture: 'gemma3'` | your `llama-cpp-python` is too old: `pip install -U llama-cpp-python` |
| Banner "No usable model" | nothing in `models/current` – run `scripts/pull_model.py` (step 1) |
| Answers ignore "not in catalogue" behaviour or look odd | wrong model version, or the system prompt file was changed |
| Slow answers on CPU | use the GGUF Q4_K_M file; set `N_THREADS` to your physical core count |
| Nothing streams behind a proxy | disable proxy buffering (Caddyfile already does; for nginx add `proxy_buffering off;`) |
| Windows: update fails "file in use" | stop the server, run `pull_model.py`, start again |

## Project layout
```
app/            main.py (API) · backends.py (gguf / transformers / mock) · prompt.py (Gemma format) · updater.py · static/ (UI)
scripts/        pull_model.py · export_training_data.py
tests/          python -m pytest tests
models/ data/   model files · feedback logs
```
