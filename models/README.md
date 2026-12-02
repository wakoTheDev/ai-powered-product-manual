Put the model in `models/current/`:

* a `.gguf` file (e.g. `gemma3-1b-water-Q4_K_M.gguf`), **or**
* the `merged_model` folder produced by the training notebook (config.json, model.safetensors, tokenizer files ...)

Easiest: `python scripts/pull_model.py --from-dir <path to the downloaded folder or .gguf file>`
