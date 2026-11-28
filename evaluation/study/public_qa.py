"""Evaluate the document endpoints on the first 12 QASPER papers and HotpotQA rows."""
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
if not os.getenv("DATABASE_URL"):
    raise SystemExit("Use a disposable database")
from app.main import app

def tokens(s):
    return re.findall(r"\w+", re.sub(r"\b(a|an|the)\b"," ",s.lower()))

def score(pred, ref):
    a,b=tokens(pred),tokens(ref)
    overlap=sum((Counter(a)&Counter(b)).values())
    return (a==b,2*overlap/(len(a)+len(b)) if a or b else 1)

def example(name,r):
    if name=="hotpot":
        sections=["\n".join([title,*sentences]) for title,sentences in zip(r["context"]["title"],r["context"]["sentences"])]
        return r["id"],"\n\n".join(sections),r["question"],[r["answer"]]
    sections=[r["title"],r["abstract"]]
    for title,paragraphs in zip(r["full_text"]["section_name"],r["full_text"]["paragraphs"]):
        sections.extend([title or "",*paragraphs])
    qa=r["qas"]
    refs=[]
    for answer in qa["answers"][0]["answer"]:
        if answer["unanswerable"]:
            refs.append("")
        elif answer["yes_no"] is not None:
            refs.append("yes" if answer["yes_no"] else "no")
        else:
            refs.append(answer["free_form_answer"] or ", ".join(answer["extractive_spans"]))
    return qa["question_id"][0],"\n\n".join(sections),qa["question"][0],refs

if __name__=="__main__":
    client=TestClient(app)
    suffix = "_holdout" if "--holdout" in sys.argv[2:] else ""
    dest=Path(__file__).with_name("public_qa"+suffix+("_verified" if "--verified" in sys.argv else "")+"_results.jsonl")
    done={json.loads(s)["id"] for s in dest.read_text().splitlines()} if dest.exists() else set()
    for name in ["qasper","hotpot"]:
        rows=json.loads((Path(sys.argv[1])/(name+suffix+".json")).read_text())["rows"]
        for row in rows:
            ident,body,question,refs=example(name,row["row"])
            if ident in done:
                continue
            response=client.post("/api/documents/upload",files={"file":(name+".txt",body,"text/plain")})
            response.raise_for_status()
            url="/api/documents/"+response.json()["doc_id"]
            try:
                response=client.post(url+"/study",json={"mode":"ask","question":question})
                items=response.json().get("items",[])
                prediction=" ".join(i["answer"] for i in items)
                em,f1=map(max,zip(*(score(prediction,r) for r in refs)))
                result=dict(dataset=name,id=ident,prediction=prediction,status=response.status_code,
                            exact=bool(em and response.is_success),f1=f1 if response.is_success else 0,
                            citations=len(items),quotes_verbatim=all(i["quote"] in body for i in items))
                with dest.open("a") as out:
                    print(json.dumps(result),file=out)
            finally:
                client.delete(url).raise_for_status()
