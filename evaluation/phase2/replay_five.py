"""Replay the first five historical cases on the current extractor."""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if os.environ.get("DATABASE_URL","").split("/")[-1] != "memory_phase1_20261210":
    raise SystemExit("Use the isolated Phase 1 database")
sys.path.insert(0, str(HERE.parent/"synthetic"))
from experiment import evaluate

cases = json.loads((HERE.parent/"synthetic/test_cases.json").read_text())
results = []
for case in cases[:5]:
    results.append(evaluate(case))
    print(case["id"],results[-1]["correct"],flush=True)
(HERE/"replay_five.json").write_text(json.dumps(results,indent=2)+"\n")
