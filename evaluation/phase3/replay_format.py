"""Replay only changed reader inputs from the recorded 30-case withdrawal run."""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if not os.environ.get("DATABASE_URL", "").split("/")[-1].startswith("memory_phase3_"):
    raise SystemExit("Use an isolated memory_phase3_* database")
sys.path.insert(0, str(HERE.parent / "synthetic"))
from experiment import answer, normalized
from app.services.context import direct_statement


def format_context(block, atoms):
    # A single unprefixed declaration identifies a confirmed direct lookup.
    lines = block.splitlines()
    if len(lines) != 3 or lines[0] != "<memory context>" or lines[-1] != "</memory context>":
        return block
    if not any(a["active"] and a["subject"] == "user" and a["quote"] == lines[1] for a in atoms):
        return block
    lines[1] = direct_statement(lines[1])
    return "\n".join(lines)


def replay(row):
    case = row["case"]
    evidence = row["evidence"]
    contexts = evidence["contexts"]
    block = format_context(contexts["memory"], evidence["atoms"])
    row["regenerated_arms"] = []
    if block != contexts["memory"]:
        contexts["memory"] = block
        response = answer(case["query"], block)
        row["answers"]["memory"] = response
        row["regenerated_arms"].append("memory")
        expected = normalized(case["expected"])
        stale = normalized(case["stale"] or "")
        text = normalized(response)
        row["correct"]["memory"] = expected in text and not (stale and stale in text)
        row["injected"] = expected in normalized(block)
    return row


if __name__ == "__main__":
    source = HERE / "withdrawal_results.jsonl"
    dest = HERE / "direct_results.jsonl"
    existing = {}
    if dest.exists():
        for line in dest.read_text().splitlines():
            row = json.loads(line)
            existing[row["id"]] = row["case"]
    with dest.open("a") as stream:
        for line in source.read_text().splitlines():
            row = json.loads(line)
            key = row["id"]
            if key in existing:
                if existing[key] != row["case"]:
                    raise ValueError(f"Fixture changed for case {key}")
                continue
            replay(row)
            print(json.dumps(row), file=stream, flush=True)
            print(key, row["regenerated_arms"], row["correct"]["memory"], flush=True)
