"""Phase 4.2: Verify LongMemEval oracle pilot and local-reader comparison artifacts."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[2]
PILOT_PATH = ROOT / "frontend" / "public" / "longmemeval-pilot.json"
READERS_PATH = ROOT / "frontend" / "public" / "local-reader-results.json"


def verify_pilot(path: Path = PILOT_PATH) -> dict:
    data = json.loads(path.read_text())
    cases = data.get("cases", data) if isinstance(data, dict) else data
    arms = ("none", "vector", "architecture")
    arm_stats = {}
    for arm in arms:
        f1s = [c["arms"][arm]["f1"] for c in cases]
        exacts = [1 if c["arms"][arm]["exact"] else 0 for c in cases]
        recalls = [c["arms"][arm]["recall"] for c in cases if c["arms"][arm].get("recall") is not None]
        arm_stats[arm] = {
            "n": len(cases),
            "mean_f1": round(mean(f1s), 4) if f1s else 0.0,
            "exact_correct": sum(exacts),
            "mean_session_recall_at_8": round(mean(recalls), 4) if recalls else None,
            "recall_denominator": len(recalls),
        }
    return {
        "n_cases": len(cases),
        "categories": [c.get("category") for c in cases],
        "arms": arm_stats,
        "dataset_files_present": {
            "longmemeval_oracle": Path("/private/tmp/longmemeval_oracle.json").exists(),
            "longmemeval_s": Path("/private/tmp/longmemeval_s.json").exists(),
            "longmemeval_m": Path("/private/tmp/longmemeval_m.json").exists(),
        },
    }


def verify_local_readers(path: Path = READERS_PATH) -> dict:
    data = json.loads(path.read_text())
    rows = data.get("results", data) if isinstance(data, dict) else data
    if isinstance(rows, dict):
        return {"format": "summary_dict", "keys": list(rows.keys())}
    return {"format": "list", "n_rows": len(rows)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify LongMemEval pilot and local reader artifacts.")
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "phase4" / "longmemeval_verification.json")
    args = parser.parse_args()

    report = {
        "longmemeval_pilot": verify_pilot(),
        "local_readers": verify_local_readers(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
