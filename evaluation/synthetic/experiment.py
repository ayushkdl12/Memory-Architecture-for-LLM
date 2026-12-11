"""Frozen synthetic dialogues. Isolated, rollback-only memory evaluation with a local LLM."""
import argparse
import json
import os
import random
import re
import sys
import time
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/"evaluation/locomo"), str(ROOT/"backend")]
from run import embed, ollama
from replay import IndexedVectors
from app.config import settings
from app.database import SessionLocal
from app.demo import get_or_create_demo_user
from app.models import MemoryAtom, ChatSession, Message
from app.provider import get_llm
from app.services.context import assemble_memory_context
from app.services.extractor import MemoryExtractor
from app.services.retrieval import RetrievalEngine
from app.services.temporal import TemporalManager
from sqlalchemy import select

OUT = Path(__file__).parent
FIELDS = [
    ("My employer is {}.", "Who is my employer?"),
    ("My preferred editor is {}.", "Which editor do I prefer?"),
    ("My project is called {}.", "What is my project called?"),
    ("My hometown is {}.", "What is my hometown?"),
    ("My favorite game is {}.", "Which game is my favorite?"),
]
NAMES = ["Alder","Birch","Cedar","Dune","Elm","Fern","Grove","Hazel","Iris","Juniper",
         "Kestrel","Lark","Maple","Nova","Orchid","Pine","Quartz","Reed","Sage","Thistle"]

def scenarios(count,seed):
    rng=random.Random(seed)
    cases=[]
    for i in range(count):
        template, question=FIELDS[(i//3)%len(FIELDS)]
        first,second=rng.sample(NAMES,2)
        original=f"{first} {rng.randint(100,999)}"
        revised=f"{second} {rng.randint(100,999)}"
        group=["update","recall","clutter"][i%3]
        messages=[template.format(original)]
        if group=="update":
            messages.append("That has changed. "+template.format(revised))
        elif group=="clutter":
            messages.extend(["Hello again!", "Thanks, see you later."])
        cases.append(dict(id=i,group=group,turns=messages,query=question,
                          expected=revised if group=="update" else original,
                          stale=original if group=="update" else None))
    return cases

def answer(question, context):
    prompt=("Answer the question briefly using only the supplied context. If the answer is absent, reply Unknown.\n"
            +context+"\nQuestion: "+question)
    return ollama("generate",model="llama3.2:3b",prompt=prompt,stream=False,
                  options={"temperature":0,"seed":42,"num_predict":30})["response"].strip()

def normalized(text):
    return " ".join(re.findall(r"\w+",text.casefold()))

def evaluate(case):
    with SessionLocal() as db:
        user=get_or_create_demo_user(db)
        if db.scalar(select(MemoryAtom).where(MemoryAtom.user_id==user.user_id).limit(1)):
            raise RuntimeError("Use an empty disposable database")
        extractor=MemoryExtractor(get_llm())
        elapsed=[]
        manager = TemporalManager(db)
        previous_id = None
        for message in case["turns"]:
            session=ChatSession(user_id=user.user_id,title="Synthetic session")
            db.add(session)
            db.flush()
            msg=Message(session_id=session.session_id,role="user",content=message)
            db.add(msg)
            db.flush()
            start=time.perf_counter()
            atoms=extractor.extract(message,"")
            elapsed.append(time.perf_counter()-start)
            # The ordered turns belong to one case, even across session boundaries.
            manager.withdraw_previous(user.user_id, message, previous_id)
            previous_id = msg.message_id
            manager.process_atoms(user.user_id,session.session_id,msg.message_id,atoms)
        all_atoms=db.scalars(select(MemoryAtom)).all()
        q=case["query"]
        texts=list(dict.fromkeys([q,*case["turns"],*[a.content for a in all_atoms]]))
        vectors=dict(zip(texts,embed(texts)))
        active=[a for a in all_atoms if a.is_active]
        index=IndexedVectors(active,vectors,vectors)
        kept=RetrievalEngine(db,index,index).retrieve(user.user_id,q)
        block,included=assemble_memory_context(kept)
        quote_lines=[]
        for item in included:
            atom=item["atom"]
            quote=atom.source_quote or "[source quote unavailable]"
            quote_lines.append(f"{atom.content} [source: {quote}]")
        quote_block="\n".join(["<memory context>", *quote_lines, "</memory context>"]) if quote_lines else ""
        raw=sorted(case["turns"],key=lambda t:float(vectors[q]@vectors[t]),reverse=True)[:8]
        contexts={"stateless":"","vector":"\n".join(raw),"memory":block,"memory_quotes":quote_block}
        answers={name:answer(q,ctx) for name,ctx in contexts.items()}
        expected=normalized(case["expected"])
        def correct(text):
            return expected in normalized(text) and not (case["stale"] and normalized(case["stale"]) in normalized(text))
        return dict(id=case["id"],group=case["group"],answers=answers,
                    evidence=dict(contexts=contexts,
                                  atoms=[dict(subject=a.subject, attribute=a.attribute,
                                              value=a.value, active=a.is_active, quote=a.source_quote)
                                         for a in all_atoms]),
                    correct={name:bool(correct(text)) for name,text in answers.items()},
                    stored=any(expected in normalized(a.content) for a in active),
                    injected=expected in normalized(block),extraction_seconds=elapsed,
                    active_atoms=len(active),total_atoms=len(all_atoms))

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("split",choices=["pilot","test"])
    split=parser.parse_args().split
    cases=scenarios(15,391) if split=="pilot" else scenarios(150,816)
    (OUT/(split+"_cases.json")).write_text(json.dumps(cases,indent=2)+"\n")
    dest=Path(os.getenv("SYNTHETIC_OUTPUT", str(OUT/(split+"_results.jsonl"))))
    done={json.loads(s)["id"] for s in dest.read_text().splitlines()} if dest.exists() else set()
    for case in cases:
        if case["id"] not in done:
            result=evaluate(case)
            with dest.open("a") as f:
                print(json.dumps(result),file=f)
