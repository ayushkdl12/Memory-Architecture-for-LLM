"""Paired Phase 3 replay using a frozen deterministic 30-case holdout.
This local pilot is not independently authored; preserve as exploratory evidence.
"""
import json
import os
import random
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
if not os.getenv("DATABASE_URL", "").split("/")[-1].startswith("memory_phase3_"):
    raise SystemExit("Use an isolated memory_phase3_* database")
sys.path.insert(0, str(ROOT/"evaluation"/"synthetic"))
import experiment as exp


def make_cases():
    rng=random.Random(20261211)
    names=exp.NAMES
    cases=[]
    templates=[("My employer is {}.","Who is my employer?"),("My preferred editor is {}.","Which editor do I prefer?"),("My project is called {}.","What is my project called?"),("My hometown is {}.","What is my hometown?"),("My favorite game is {}.","Which game is my favorite?")]
    for i in range(30):
        template,q=templates[i%5]; a,b=rng.sample(names,2); old=f"{a} {rng.randint(100,999)}"; new=f"{b} {rng.randint(100,999)}"
        category=["replacement","two_people","compatible","negation","missing"][i//6]
        if category=="replacement": turns=[template.format(old),"This has changed: "+template.format(new)]; expected=new; stale=old
        elif category=="two_people": turns=[template.format(old),f"My colleague's {template.split('My ')[1].split(' is')[0]} is {new}."]; expected=old; stale=None
        elif category=="compatible": turns=[template.format(old),"I still prefer that, and also my backup is "+new+"."]; expected=old; stale=None
        elif category=="negation": turns=[template.format(old),"Actually, I do not have a current answer to that."]; expected="Unknown"; stale=None
        else: turns=["I like working with teams.","I have not told you that detail."]; expected="Unknown"; stale=None
        cases.append(dict(id=i,group=category,category=category,turns=turns,query=q,expected=expected,stale=stale))
    return cases

def run(case):
    result = exp.evaluate(case)
    result["quote_arm_status"] = "implemented in evaluator"
    result["case"] = case
    return result


if __name__ == "__main__":
    if not os.getenv("PHASE3_OUTPUT"):
        raise SystemExit("Set PHASE3_OUTPUT to a new JSONL path or an interrupted run")
    out = Path(os.environ["PHASE3_OUTPUT"])
    holdout = Path(os.getenv("PHASE3_HOLDOUT", HERE / "untouched_holdout.json"))
    cases = json.loads(holdout.read_text())
    by_id = {case["id"]: case for case in cases}
    if len(by_id) != len(cases):
        raise SystemExit("Duplicate case IDs in input")
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            row = json.loads(line)
            key = row["id"]
            if key in done or row.get("case") != by_id.get(key) or "correct" not in row:
                raise SystemExit(f"Unmatched or incomplete record {key} in {out}")
            done.add(key)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a") as stream:
        for case in cases:
            if case["id"] in done:
                continue
            # Stop on provider failure. A retry resumes at this case.
            result = run(case)
            print(json.dumps(result), file=stream, flush=True)
            print(case["id"], result["correct"], flush=True)
