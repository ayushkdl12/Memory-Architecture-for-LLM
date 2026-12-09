"""Validate every paired result and publish the correction pilot summary."""
import json
import re
from pathlib import Path
from statistics import median

out = Path(__file__).resolve().parent
cases = json.loads((out/"cases.json").read_text())
rows = [json.loads(line) for line in (out/"results.jsonl").read_text().splitlines()]
if [r["id"] for r in rows] != [c[0] for c in cases]:
    raise ValueError("Incomplete or out-of-order paired results")
arms = ["none","raw","atoms","hybrid"]
summary = {}
for arm in arms:
    results = [r["results"][arm] for r in rows]
    summary[arm] = dict(correct=sum(a["correct"] for a in results),
                        stale=sum(a["stale_mentioned"] for a in results),
                        injected=sum(a["injected"] for a in results),
                        ttft=median(a["ttft_seconds"] for a in results),
                        total=median(a["total_seconds"] for a in results))
for r in rows:
    def contains(value):
        return bool(re.search(r"(?<!\w)"+re.escape(r["expected"])+r"(?!\w)",value,re.I))
    r["update_captured"] = any(contains(a["value"]) for a in r["captured"][-1])
    r["update_active"] = any(contains(a["value"]) for a in r["active"])
    for arm in arms:
        ans = r["results"][arm]
        assert len(ans["context"].encode()) <= 768
        assert ans["injected"] == contains(ans["context"])
    for turn, atoms in zip(r["turns"],r["captured"],strict=True):
        assert all(a["source_quote"] and a["source_quote"] in turn for a in atoms)
result = dict(cases=rows,summary=summary,manifest=json.loads((out/"manifest.json").read_text()))
(out.parents[1]/"frontend/public/grounding-pilot.json").write_text(json.dumps(result,indent=2)+"\n")
print(json.dumps(summary,indent=2))
