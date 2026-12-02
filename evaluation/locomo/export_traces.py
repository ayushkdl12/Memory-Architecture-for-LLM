"""Export only the evidence captured by the historical MC10 runs."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evaluation/locomo"


def export():
    cases = {}
    sessions = {}
    for sample in json.loads((ROOT/"data/locomo10.json").read_text()):
        turns = {}
        for key, rows in sample["conversation"].items():
            if key.startswith("session_") and isinstance(rows,list):
                for turn in rows:
                    turns[turn["dia_id"]] = dict(id=turn["dia_id"],source=key,
                                                text=turn["speaker"] + ": " + turn["text"])
        sessions[sample["sample_id"]] = turns
    for line in (OUT/"predictions.jsonl").read_text().splitlines():
        r = json.loads(line)
        cases[r["id"]] = {"vector":r["retrieved"]}
    for line in (OUT/"replay_predictions.jsonl").read_text().splitlines():
        r = json.loads(line)
        if r["phase"] == "before":
            cases[r["id"]].update(active=r["active"], evidence=r["evidence_by_atom"], injected=r["injected"])
    (ROOT/"frontend/public/locomo-traces.json").write_text(json.dumps(dict(cases=cases,sessions=sessions),separators=(",",":")))


if __name__ == "__main__":
    export()
