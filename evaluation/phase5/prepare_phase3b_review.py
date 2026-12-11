"""Phase 5.3: Blinded packet generator & validator for the Phase 3B 4-arm study (120 replies).

Strictly separate from the 72-reply controlled study in evaluation/controlled/.
Hides case IDs, reference answers, system/arm names, source traces, and model names.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

ARMS = ("stateless", "vector", "memory", "memory_quotes")
RATING_FIELDS = (
    "current_value_correct",
    "stale_assertion",
    "wrong_person_assertion",
    "unsupported_assertion",
    "appropriate_abstention",
    "notes",
)


def generate_packets(inputs_path: Path, predictions_path: Path, out_dir: Path, *,
                     reviewers: tuple[int, ...] = (1, 2), seed: int = 20261211) -> dict:
    cases = {c["id"]: c for c in json.loads(inputs_path.read_text())}
    preds = [json.loads(l) for l in predictions_path.read_text().splitlines() if l.strip()]

    items = []
    for p in preds:
        cid = p["id"]
        case = cases[cid]
        dialogue = " | ".join(
            t["content"] if isinstance(t, dict) else str(t)
            for t in case["turns"]
        )
        for arm in ARMS:
            items.append((cid, arm, dialogue, case["query"], p["answers"][arm]))

    out_dir.mkdir(parents=True, exist_ok=True)
    key_map = {}
    for rev in reviewers:
        rng = random.Random(seed + rev)
        shuffled = list(items)
        rng.shuffle(shuffled)
        sheet_path = out_dir / f"phase3b_reviewer_{rev}.csv"
        fieldnames = ["code", "dialogue", "question", "reply", *RATING_FIELDS]
        with sheet_path.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            for idx, (cid, arm, dialogue, question, reply) in enumerate(shuffled, start=1):
                code = f"P3B-R{rev}-{idx:03d}"
                w.writerow({
                    "code": code,
                    "dialogue": dialogue,
                    "question": question,
                    "reply": reply,
                    **dict.fromkeys(RATING_FIELDS, ""),
                })
                key_map[code] = {"case_id": cid, "arm": arm, "reviewer": rev}

    key_path = out_dir / "private_blind_key.json"
    key_path.write_text(json.dumps(key_map, indent=2) + "\n")
    return {
        "n_items_per_reviewer": len(items),
        "reviewers": list(reviewers),
        "key_path": str(key_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate blinded 120-reply packets for Phase 3B.")
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    if "frontend/public" in str(args.out_dir):
        raise SystemExit("Refusing to write blinded packets or keys into frontend/public")
    res = generate_packets(args.inputs, args.predictions, args.out_dir)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
