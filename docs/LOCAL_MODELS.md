# Local Ollama models — installed & verified

Models pulled locally (not committed to git; weights live in the Ollama
store, `~/.ollama/models`). Select any of them with `OLLAMA_CHAT_MODEL`
in `backend/.env` — no code change needed.

## Machine used for verification

| Component | Spec |
|-----------|------|
| OS | Windows 11 Pro |
| CPU | Intel Core i5-12400 (6 cores / 12 threads) |
| RAM | 16 GB (2× 8 GB) |
| GPU | NVIDIA GeForce RTX 4060 — 8188 MiB VRAM (+ Intel UHD 730, unused) |
| Disk (C:) | ~953 GB total, ~603 GB free |
| Ollama | 0.40.22 |

## Installed models (`ollama list`, 2026-12-15)

| Model | Size | Params / quant | Purpose |
|-------|------|----------------|---------|
| `deepseek-r1:8b` | 5.2 GB | 8.2B, Q4_K_M, ctx 131072 | Reasoning chat — **new** |
| `deepseek-r1:14b` | 9.0 GB | 14.8B, Q4_K_M, ctx 131072 | Stronger reasoning chat — **new** |
| `qwen3.8:27b` | 17 GB | 27B class, Q4_K_M | Largest local model (pre-existing) |
| `gemma4:12b` | 8.0 GB | 12B class | General chat (pre-existing) |
| `all-minilm:latest` | 45 MB | — | Embeddings (`OLLAMA_EMBED_MODEL`) — **new** |

## Why these two fit this machine

- **8 GB VRAM budget:** `deepseek-r1:8b` (5.2 GB weights) loads 100% on GPU
  (`ollama ps` → `100% GPU`), leaving headroom for KV cache at ctx 4096.
- **16 GB RAM budget:** `deepseek-r1:14b` (9.0 GB weights) exceeds VRAM, so
  Ollama splits it ~62% GPU / 38% CPU (~10 GB resident) — verified answering
  via `POST /api/chat`. Expect slower tokens/s than the 8B, but usable.
- A 32B-class model (~19 GB Q4_K_M) would not fit comfortably in 16 GB RAM
  alongside Windows + the backend and was deliberately not pulled.

## Reproduce / use

```bash
ollama pull deepseek-r1:8b
ollama pull deepseek-r1:14b
ollama pull all-minilm        # embeddings, required by the backend
ollama list                   # verify
ollama ps                     # live GPU/CPU split while a model is loaded
```

Then set in `backend/.env`:

```bash
LLM_PROVIDER=ollama
OLLAMA_CHAT_MODEL=deepseek-r1:8b    # or deepseek-r1:14b
OLLAMA_EMBED_MODEL=all-minilm
```

## Caveat: thinking models vs. memory extraction

DeepSeek-R1 models emit `<think>…</think>` reasoning before the final
answer. Chat looks great, but `OllamaLLM.complete_json()` (used by the
memory extractor) asks for `format=json` — thinking tokens burn the output
budget and slow extraction, and stray reasoning text can confuse JSON
parsing. Recommendation: use R1 for interactive chat, and a non-thinking
model (`llama3.2:3b` default, or `gemma4:12b`) when extraction quality/speed
matters. The default in `backend/app/config.py` is unchanged (`llama3.2:3b`).

## Smoke-test evidence (2026-12-15)

- `deepseek-r1:8b`: `ollama run deepseek-r1:8b "Reply with exactly: OK"`
  → `` …done thinking. OK ``, exit 0.
- `deepseek-r1:14b`: `POST /api/chat` with `num_predict: 64` → well-formed
  response (`done_reason: length` at the 64-token cap, as expected for a
  thinking model mid-reasoning); `ollama ps` showed
  `deepseek-r1:14b 10 GB 38%/62% CPU/GPU`.
