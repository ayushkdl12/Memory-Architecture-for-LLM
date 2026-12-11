"""Paired Phase 3 replay using a frozen deterministic 30-case holdout.
This local pilot is not independently authored; preserve as exploratory evidence.
"""
import json, os, sys, time, random
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
if not os.getenv("DATABASE_URL", "").split("/")[-1].startswith("memory_phase3_"):
    raise SystemExit("Use an isolated memory_phase3_* database")
sys.path.insert(0, str(ROOT/"evaluation"/"synthetic"))
import experiment as exp
from app.services.context import assemble_memory_context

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
    model=exp.get_llm(); calls=[]; atoms=[]; contexts={}
    original_extract=exp.MemoryExtractor.extract
    def extract(self,message,history):
        out=original_extract(self,message,history); atoms.extend(out); return out
    def read(q,c): return exp.answer(q,c)
    with patch.object(exp.MemoryExtractor,"extract",extract):
        result=exp.evaluate(case)
    result["quote_arm_status"] = "implemented in evaluator"
    result["case"] = case
    return result

if __name__=="__main__":
    out=HERE/"untouched_pilot_results.jsonl"; out.write_text("")
    cases=make_cases(); (HERE/"untouched_holdout.json").write_text(json.dumps(cases,indent=2)+"\n")
    for c in cases:
        try:
            r=run(c); out.open("a").write(json.dumps(r)+"\n"); print(c["id"],r["correct"],flush=True)
        except Exception as e:
            row={"id":c["id"],"category":c["category"],"error":repr(e)}; out.open("a").write(json.dumps(row)+"\n"); print(row,flush=True)
