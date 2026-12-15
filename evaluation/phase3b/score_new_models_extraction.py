"""Xtensap: score a run_new_models_extraction.py output file.

Prints per-arm totals and per-group breakdowns, extraction latency, and
stored/injected rates. Usage:
  python score_new_models_extraction.py evaluation/phase3b/runs/<model>_synthetic.jsonl
Baselines (llama3.2:3b, DB-backed): synthetic 150 -> stateless 0, vector 136,
memory 120 (test_results.jsonl) / memory 147, memory_quotes 150
(fourarm_150_audit.json, current code replay); holdout 30 -> memory 30,
memory_quotes 30 after the phase-3 fixes (compare_runs.py final column).
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path


def main() -> None:
    path = Path(sys.argv[1])
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    arms = ["stateless", "vector", "memory", "memory_quotes"]
    print(f"{path.name}: n={len(rows)} groups={dict(Counter(r['group'] for r in rows))}")
    for arm in arms:
        ok = sum(r["correct"].get(arm, False) for r in rows)
        print(f"  {arm}: {ok}/{len(rows)} = {ok/len(rows)*100:.1f}%")
        for g in sorted({r["group"] for r in rows}):
            sub = [r for r in rows if r["group"] == g]
            c = sum(r["correct"].get(arm, False) for r in sub)
            print(f"    {g}: {c}/{len(sub)}")
    ext = [s for r in rows for s in r["extraction_seconds"]]
    print(f"  extraction s: median={statistics.median(ext):.2f} mean={statistics.mean(ext):.2f} "
          f"p95={sorted(ext)[int(0.95*len(ext))-1]:.2f} max={max(ext):.2f} n_turns={len(ext)}")
    print(f"  stored(expected in active atoms): {sum(r['stored'] for r in rows)}/{len(rows)}"
          f"  injected(expected in memory ctx): {sum(r['injected'] for r in rows)}/{len(rows)}")


if __name__ == "__main__":
    main()
