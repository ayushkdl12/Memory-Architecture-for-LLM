"""Verify the correction against recorded live evidence, then summarize the paired run."""
import json
from pathlib import Path

here = Path(__file__).resolve().parent
rows = json.loads((here / "editor_fix.json").read_text())
assert [r["id"] for r in rows] == list(range(5)), "Incomplete five-case run"
case = rows[3]
for turn, value in zip(case["turns"], ["Maple 769", "Grove 676"], strict=True):
    assert [(a["memory_type"], a["subject"], a["attribute"], a["value"])
            for a in turn["accepted"]] == [("PREFERENCE", "user", "editor", value)]
assert case["total_atoms"] == 2 and case["active_atoms"] == 1
prompt = case["contexts"]["memory"]
assert "Grove 676" in prompt and "Maple" not in prompt and "769" not in prompt
print(prompt, case["answers"]["memory"], sep="\n")
for arm in ("stateless", "vector", "memory"):
    print(arm, sum(r["correct"][arm] for r in rows), "/", len(rows))
