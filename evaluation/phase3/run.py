"""Trace the live Phase 2 pipeline without changing its prompts or scorer."""
import argparse
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
database = os.getenv("DATABASE_URL", "").split("/")[-1]
if database != "memory_phase1_20261210" and not database.startswith("memory_phase3_"):
    raise SystemExit("Use an isolated Phase 3 or original Phase 1 database")
sys.path.insert(0, str(HERE.parent/"synthetic"))
import experiment as exp

def trace(case):
    model = exp.get_llm()
    calls, accepted, contexts = [], [], {}
    generate, extract, answer = model.complete_json, exp.MemoryExtractor.extract, exp.answer
    def capture(prompt, **kwargs):
        data = generate(prompt, **kwargs)
        calls.append(data)
        return data
    def extract_turn(self, message, history):
        first = len(calls)
        atoms = extract(self, message, history)
        accepted.append(dict(message=message, proposals=calls[first:], accepted=atoms))
        return atoms
    def read(question, context):
        contexts[len(contexts)] = context
        return answer(question, context)
    with patch.object(model,"complete_json",capture), patch.object(exp.MemoryExtractor,"extract",extract_turn), patch.object(exp,"answer",read):
        result = exp.evaluate(case)
    return dict(**result, turns=accepted, contexts=dict(zip(result["answers"], contexts.values(),strict=True)))

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run", choices=["before", "after", "editor_fix"])
    parser.add_argument(
        "--output",
        type=Path,
        help="Write a new trace file; refusing to overwrite historical artifacts.",
    )
    args = parser.parse_args()
    mode = args.run
    cases = json.loads((HERE.parent / "synthetic/test_cases.json").read_text())
    output = args.output or (HERE / "runs" / f"{mode}-{os.getpid()}.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise SystemExit(f"Refusing to overwrite existing evidence: {output}")
    rows = []
    for case in ([cases[1]] if mode == "before" else cases[:5]):
        rows.append(trace(case))
        output.write_text(json.dumps(rows, default=str, indent=2) + "\n")
        print(case["id"], rows[-1]["correct"], flush=True)
