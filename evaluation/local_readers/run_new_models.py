"""Xtensap: newer Ollama models on the FROZEN local_readers contexts.

Identical inputs to run.py (same 62 cases x 3 arms, same reader_prompt(),
same score()), only the reader MODELS and the output file differ, so rows
are directly comparable with the stored llama3.2:3b/qwen3:4b/... baselines
in predictions.jsonl. Historical predictions.jsonl is never touched.

Differences vs run.py (documented, deliberate):
- MODELS are the newly installed models (deepseek-r1:8b, deepseek-r1:14b,
  gemma4:12b, qwen3.8:27b).
- Thinking models: for free-text datasets (correction, longmemeval) we pass
  think=False so the final answer is scored, mirroring run.py which sets
  think=True only to separate reasoning for qwen3 and scores the final
  field. For locomo the JSON enum format constrains output to a letter,
  exactly as in run.py.
- num_predict raised 96 -> 512 for the free-text arms only, because R1
  reasoning tokens otherwise consume the whole budget before any final
  answer (the documented qwen3 failure mode in RESULTS.md). The locomo
  arm keeps 96 (single letter, format-constrained).
"""
from __future__ import annotations

import hashlib
import json
import random
import time
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen

import run as frozen  # same score()/cases()/reader_prompt() as the baseline

OUT = Path(__file__).resolve().parent
MODELS = ("deepseek-r1:8b", "deepseek-r1:14b", "gemma4:12b", "qwen3.8:27b")
URL = "http://127.0.0.1:11434/api/"
DEST = OUT / "predictions_new_models.jsonl"


def main() -> None:
    with urlopen(URL + "tags", timeout=60) as response:
        digests = {x["name"]: x["digest"] for x in json.load(response)["models"]}
    missing = [m for m in MODELS if m not in digests]
    if missing:
        raise SystemExit(f"Models not pulled: {missing}. Run: ollama pull <model>")

    done = set()
    if DEST.exists():
        done = {json.loads(line)["fingerprint"]
                for line in DEST.read_text(encoding="utf-8").splitlines() if line.strip()}
        print(f"resuming: {len(done)} rows already in {DEST.name}", flush=True)

    total = 0
    for model in MODELS:
        for dataset, key, question, contexts, reference, stale in frozen.cases():
            arms = list(frozen.ARMS)
            random.Random(key).shuffle(arms)  # identical arm order to run.py
            for arm in arms:
                prompt = frozen.reader_prompt(dataset, contexts[arm], question)
                # Same decoding as run.py except the documented budget change.
                num_predict = 96 if dataset == "locomo" else 512
                payload = dict(
                    model=model, prompt=prompt, stream=False,
                    options=dict(temperature=0, seed=42, num_ctx=4096,
                                 num_predict=num_predict),
                )
                if dataset == "locomo":
                    payload["format"] = {"type": "string", "enum": list("ABCDEFGHIJ")}
                # Thinking models: suppress reasoning so the scored answer is
                # the final field (letter-choice arm is format-constrained).
                if model.startswith(("deepseek-r1", "qwen3", "gemma4")):
                    payload["think"] = dataset != "locomo"
                identity = [digests[model], dataset, key, arm, payload, reference, stale]
                fingerprint = hashlib.sha256(
                    json.dumps(identity).encode()).hexdigest()
                if fingerprint in done:
                    continue
                t0 = time.perf_counter()
                req = Request(URL + "generate", data=json.dumps(payload).encode(),
                              headers={"Content-Type": "application/json"})
                try:
                    with urlopen(req, timeout=900) as response:
                        body = json.load(response)
                    answer = (body.get("response") or "").strip()
                    row = dict(
                        dataset=dataset, case=key, arm=arm, model=model,
                        digest=digests[model], fingerprint=fingerprint,
                        question=question, context=contexts[arm], answer=answer,
                        reference=reference, stop=body.get("done_reason"),
                        seconds=body.get("total_duration", 0) / 1e9
                        if body.get("total_duration") else round(time.perf_counter() - t0, 3),
                        eval_count=body.get("eval_count"),
                        **frozen.score(dataset, answer, reference, stale),
                    )
                except Exception as exc:  # provider failure != model error
                    row = dict(
                        dataset=dataset, case=key, arm=arm, model=model,
                        digest=digests[model], fingerprint=fingerprint,
                        question=question, context=contexts[arm], answer="",
                        reference=reference, stop="api_error",
                        seconds=round(time.perf_counter() - t0, 3),
                        eval_count=None, api_error=str(exc),
                        **frozen.score(dataset, "", reference, stale),
                    )
                with DEST.open("a", encoding="utf-8") as output:
                    print(json.dumps(row), file=output, flush=True)
                total += 1
                print(f"{model} {dataset} {key} {arm} "
                      f"correct={row.get('correct')} stop={row['stop']} "
                      f"{row['seconds']:.1f}s", flush=True)
    print(f"done: {total} new generations -> {DEST}")


if __name__ == "__main__":
    main()
