"""Phase 3B.2: Safe 150-case historical replay on the current architecture.

Reads frozen evaluation/synthetic/test_cases.json unchanged, requires an
isolated memory_phase3b_* database and a fresh output path, and compares
current predictions against archived evaluation/synthetic/test_results.jsonl
by case ID.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent

DEFAULT_CASES = ROOT / "evaluation" / "synthetic" / "test_cases.json"
DEFAULT_ARCHIVE = ROOT / "evaluation" / "synthetic" / "test_results.jsonl"
DEFAULT_OUTPUT = HERE / "runs" / "replay_150_results.jsonl"
DEFAULT_REPORT = HERE / "runs" / "replay_150_comparison.json"


def _require_isolated_db() -> str:
    db_url = os.getenv("DATABASE_URL", "")
    db_name = db_url.split("/")[-1]
    if not db_name.startswith("memory_phase3b_"):
        raise SystemExit(
            f"Refusing to run on non-isolated database '{db_name}'. "
            "Set DATABASE_URL to a dedicated memory_phase3b_* database."
        )
    return db_name


def load_jsonl_by_id(path: Path) -> dict[int, dict]:
    rows = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        cid = row["id"]
        if cid in rows:
            raise ValueError(f"Duplicate id {cid} in {path}")
        rows[cid] = row
    return rows


def compare_runs(cases: list[dict], archive_by_id: dict[int, dict], current_by_id: dict[int, dict]) -> dict:
    case_by_id = {c["id"]: c for c in cases}
    if set(case_by_id) != set(archive_by_id) or set(case_by_id) != set(current_by_id):
        raise ValueError("Case IDs do not match across cases, archive, and current results")

    arms = ["stateless", "vector", "memory"]
    overall = {}
    by_group = defaultdict(dict)

    for arm in arms:
        arch_ok = sum(1 for cid in case_by_id if archive_by_id[cid]["correct"][arm])
        curr_ok = sum(1 for cid in case_by_id if current_by_id[cid]["correct"][arm])
        wins = [cid for cid in sorted(case_by_id)
                if not archive_by_id[cid]["correct"][arm] and current_by_id[cid]["correct"][arm]]
        losses = [cid for cid in sorted(case_by_id)
                  if archive_by_id[cid]["correct"][arm] and not current_by_id[cid]["correct"][arm]]
        ties_ok = sum(1 for cid in case_by_id
                      if archive_by_id[cid]["correct"][arm] and current_by_id[cid]["correct"][arm])
        ties_fail = sum(1 for cid in case_by_id
                        if not archive_by_id[cid]["correct"][arm] and not current_by_id[cid]["correct"][arm])
        overall[arm] = {
            "n": len(case_by_id),
            "archived_correct": arch_ok,
            "current_correct": curr_ok,
            "wins": wins,
            "losses": losses,
            "ties_correct": ties_ok,
            "ties_incorrect": ties_fail,
        }

        for grp in sorted({c["group"] for c in cases}):
            gids = [c["id"] for c in cases if c["group"] == grp]
            by_group[grp][arm] = {
                "n": len(gids),
                "archived_correct": sum(1 for cid in gids if archive_by_id[cid]["correct"][arm]),
                "current_correct": sum(1 for cid in gids if current_by_id[cid]["correct"][arm]),
                "wins": [cid for cid in gids if not archive_by_id[cid]["correct"][arm] and current_by_id[cid]["correct"][arm]],
                "losses": [cid for cid in gids if archive_by_id[cid]["correct"][arm] and not current_by_id[cid]["correct"][arm]],
            }

    curr_quotes = sum(1 for cid in case_by_id if current_by_id[cid]["correct"].get("memory_quotes"))
    quotes_by_group = {
        grp: sum(1 for c in cases if c["group"] == grp and current_by_id[c["id"]]["correct"].get("memory_quotes"))
        for grp in sorted({c["group"] for c in cases})
    }

    regressions = []
    for cid in sorted(case_by_id):
        for arm in arms:
            if archive_by_id[cid]["correct"][arm] and not current_by_id[cid]["correct"][arm]:
                regressions.append({
                    "id": cid,
                    "group": case_by_id[cid]["group"],
                    "arm": arm,
                    "query": case_by_id[cid]["query"],
                    "expected": case_by_id[cid]["expected"],
                    "archived_answer": archive_by_id[cid]["answers"][arm],
                    "current_answer": current_by_id[cid]["answers"][arm],
                })

    unique_queries = Counter(c["query"] for c in cases)
    return {
        "n_cases": len(cases),
        "reader_settings": {
            "model": "llama3.2:3b",
            "temperature": 0,
            "seed": 42,
            "num_predict": 30,
            "embed_model": "all-minilm",
            "scorer": "normalized_containment_minus_stale",
        },
        "overall": overall,
        "by_group": dict(by_group),
        "current_memory_quotes_correct": curr_quotes,
        "current_memory_quotes_by_group": quotes_by_group,
        "regressions": regressions,
        "template_repetition": {
            "unique_queries": len(unique_queries),
            "query_counts": dict(unique_queries),
            "note": (
                "All 150 cases are generated from 5 fixed sentence templates and 3 fixed group structures "
                "(update/recall/clutter), so generalization beyond explicit slot templates cannot be inferred."
            ),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay 150 historical synthetic cases safely.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--archive", type=Path, default=DEFAULT_ARCHIVE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--resume", action="store_true", help="Resume an existing output file.")
    args = parser.parse_args()

    if args.output.resolve() == DEFAULT_ARCHIVE.resolve():
        raise SystemExit("Refusing to overwrite historical test_results.jsonl")

    db_name = _require_isolated_db()
    cases = json.loads(args.cases.read_text())
    archive_by_id = load_jsonl_by_id(args.archive)

    if args.output.exists() and not args.resume:
        raise SystemExit(f"Output {args.output} already exists. Pass --resume or choose a fresh path.")

    sys.path.insert(0, str(ROOT / "evaluation" / "synthetic"))
    import experiment as exp

    done: dict[int, dict] = {}
    if args.output.exists() and args.resume:
        done = load_jsonl_by_id(args.output)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("a") as f:
        for case in cases:
            cid = case["id"]
            if cid in done:
                continue
            res = exp.evaluate(case)
            print(json.dumps(res), file=f, flush=True)
            done[cid] = res
            if (cid + 1) % 25 == 0 or cid == len(cases) - 1:
                print(f"[{db_name}] completed {len(done)}/{len(cases)}", flush=True)

    summary = compare_runs(cases, archive_by_id, done)
    summary["database"] = db_name
    summary["output_path"] = str(args.output)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(summary, indent=2) + "\n")
    print("Overall:", json.dumps(summary["overall"], indent=2))
    print("Memory quotes correct:", summary["current_memory_quotes_correct"], "/", summary["n_cases"])


if __name__ == "__main__":
    main()
