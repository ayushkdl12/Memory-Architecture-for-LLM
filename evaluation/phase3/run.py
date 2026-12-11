"""Trace the live Phase 2 pipeline without changing its prompts or scorer."""
import argparse
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if os.getenv("DATABASE_URL","").split("/")[-1] != "memory_phase1_20261210":
    raise SystemExit("Use the isolated Phase 1 database")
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
    parser.add_argument("run",choices=["before","after","editor_fix"])
    mode = parser.parse_args().run
    cases = json.loads((HERE.parent/"synthetic/test_cases.json").read_text())
    rows = []
    for case in ([cases[1]] if mode=="before" else cases[:5]):
        rows.append(trace(case))
        (HERE/(mode+".json")).write_text(json.dumps(rows,default=str,indent=2)+"\n")
        print(case["id"],rows[-1]["correct"],flush=True)
