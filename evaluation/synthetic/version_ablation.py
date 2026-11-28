"""Measure the effect of filtering closed versions on the 50 held-out update cases."""
import json
from datetime import datetime, timezone
from pathlib import Path
from experiment import (SessionLocal, get_or_create_demo_user, MemoryExtractor, get_llm,
                        ChatSession, Message, TemporalManager, MemoryAtom, select, embed,
                        answer, normalized, assemble_memory_context)
from app.services.retrieval import PRIORITY_RANK, TASK_KEYWORDS, _recency
from app.config import settings

OUT=Path(__file__).parent
cases=json.loads((OUT/"test_cases.json").read_text())
dest=OUT/"ablation_results.jsonl"
done={json.loads(l)["id"] for l in dest.read_text().splitlines()} if dest.exists() else set()
for case in cases:
    if case["group"]!="update" or case["id"] in done:
        continue
    with SessionLocal() as db:
        user=get_or_create_demo_user(db)
        if db.scalar(select(MemoryAtom).limit(1)):
            raise RuntimeError("Use an empty disposable database")
        extractor=MemoryExtractor(get_llm())
        for turn in case["turns"]:
            session=ChatSession(user_id=user.user_id,title="Version ablation")
            db.add(session)
            db.flush()
            msg=Message(session_id=session.session_id,role="user",content=turn)
            db.add(msg)
            db.flush()
            TemporalManager(db).process_atoms(user.user_id,session.session_id,msg.message_id,extractor.extract(turn,""))
        atoms=db.scalars(select(MemoryAtom)).all()
        q=case["query"]
        vectors=embed([q]+[a.content for a in atoms])
        ranked=sorted(zip(atoms,vectors[1:] @ vectors[0]),key=lambda pair:-pair[1])
        candidates=[(a,s) for a,s in ranked[:8] if s>=settings.retrieval_min_score or a.memory_type=="RULE"]
        now=datetime.now(timezone.utc)
        candidates.sort(key=lambda pair:(pair[0].memory_type!="RULE",PRIORITY_RANK[pair[0].priority],
                                         -_recency(pair[0],now),-pair[1]))
        cached={}
        scores={}
        outputs={}
        for mode in ["unfiltered","active"]:
            rows=[{"atom":a,"score":s} for a,s in candidates if
                  (mode=="unfiltered" or (a.is_active and a.valid_until is None)) and
                  (a.memory_type!="GOAL" or any(k in q.lower() for k in TASK_KEYWORDS))]
            block,_=assemble_memory_context(rows)
            if block not in cached:
                cached[block]=answer(q,block)
            outputs[mode]=cached[block]
            scores[mode]=(normalized(case["expected"]) in normalized(cached[block]) and
                          normalized(case["stale"]) not in normalized(cached[block]))
        with dest.open("a") as out:
            print(json.dumps(dict(id=case["id"],correct=scores,answers=outputs,
                                  changed_prompt=len(cached)>1,atoms=len(atoms))),file=out)
