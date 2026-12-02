"""Run the first official oracle item in each category and capture real retrieval traces."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if not os.environ.get("DATABASE_URL", "").endswith("/memory_eval_followup_20261201"):
    raise SystemExit("Use the isolated memory_eval_followup_20261201 database")
sys.path[:0] = [str(ROOT/"evaluation/synthetic"), str(ROOT/"evaluation/locomo"), str(ROOT/"backend")]
from experiment import (ChatSession, IndexedVectors, MemoryAtom, MemoryExtractor, Message,
                        RetrievalEngine, SessionLocal, TemporalManager, assemble_memory_context,
                        embed, get_llm, ollama, select)
from app.demo import get_or_create_demo_user

DEST = ROOT / "frontend/public/longmemeval-pilot.json"
SHA = "821a2034d219ab45846873dd14c14f12cfe7776e73527a483f9dac095d38620c"
BUDGET = 768


def metrics(prediction, reference):
    tokens = lambda s: re.findall(r"\w+", str(s).casefold())
    a, b = tokens(prediction), tokens(reference)
    common = sum((Counter(a) & Counter(b)).values())
    return {"exact": a == b, "f1": 2 * common / (len(a) + len(b)) if a or b else 1}


def run_case(q):
    raw, session_ids, sources = [], {}, {}
    date_format = "%Y/%m/%d (%a) %H:%M"
    sessions = sorted(zip(q["haystack_dates"], q["haystack_session_ids"], q["haystack_sessions"]),
                      key=lambda item: datetime.strptime(item[0], date_format))
    with SessionLocal() as db:
        if db.scalar(select(ChatSession).limit(1)) or db.scalar(select(MemoryAtom).limit(1)):
            raise ValueError("Evaluation database contains user data")
        uid = get_or_create_demo_user(db).user_id
        extractor = MemoryExtractor(get_llm())
        for date, sid, turns in sessions:
            session = ChatSession(user_id=uid,title=sid)
            db.add(session)
            db.flush()
            session_ids[session.session_id] = sid
            for i in range(0,len(turns),2):
                exchange = "\n".join(t["role"] + ": " + t["content"] for t in turns[i:i+2])
                text = date + "\n" + exchange
                source = f"{sid} · turns {i+1}–{min(i+2,len(turns))}"
                raw.append(dict(id=str(len(raw)+1), source=source, session=sid, text=text))
                msg = Message(session_id=session.session_id, role="user", content=text)
                db.add(msg)
                db.flush()
                sources[msg.message_id] = source
                created = TemporalManager(db).process_atoms(uid,session.session_id,msg.message_id,
                                                            extractor.extract(text,""))
                for change in created:
                    if change.action.startswith(("INSERT","UPDATE")):
                        db.get(MemoryAtom,change.memory_id).valid_from = datetime.strptime(date,date_format).replace(tzinfo=timezone.utc)
        db.flush()
        atoms = db.scalars(select(MemoryAtom).where(MemoryAtom.is_active.is_(True)).order_by(MemoryAtom.created_at)).all()
        active = [dict(id=str(a.memory_id), source=sources[a.source_message_id], session=session_ids[a.session_id],
                       text=a.content, kind=a.memory_type, subject=a.subject, attribute=a.attribute, value=a.value) for a in atoms]
        question = q["question"]
        texts = list(dict.fromkeys([question,*[r["text"] for r in raw],*[a.content for a in atoms]]))
        vectors = dict(zip(texts,embed(texts)))
        vector_rank = sorted(raw,key=lambda r:float(vectors[question] @ vectors[r["text"]]),reverse=True)[:8]
        index = IndexedVectors(atoms,vectors,vectors)
        ranked = RetrievalEngine(db,index,index).retrieve(uid,question)[:8]
        block,_ = assemble_memory_context(ranked)
        official = set(q["answer_session_ids"])
        by_id = {r["id"]:r for r in active}
        arms = {}
        for arm, store, ranked_items, context in [
            ("none",[],[],""), ("vector",raw,vector_rank,"\n".join(r["text"] for r in vector_rank)),
            ("architecture",active,[by_id[str(r["atom"].memory_id)] for r in ranked],block)]:
            context = context.encode()[:BUDGET].decode(errors="ignore")
            prompt = ("Answer briefly using the provided context. If the information is missing, answer Unknown.\n"
                      + "Context:\n"+context+"\nQuestion date: "+q["question_date"]+"\nQuestion: "+question)
            start = time.perf_counter()
            reply = ollama("generate",model="llama3.2:3b",prompt=prompt,stream=False,
                           options={"temperature":0,"seed":42,"num_ctx":2048,"num_predict":96})["response"].strip()
            arms[arm] = dict(store=store,retrieved=[r["id"] for r in ranked_items],context=context,answer=reply,
                             generation_seconds=time.perf_counter()-start,**metrics(reply,q["answer"]),
                             recall=len({r["session"] for r in ranked_items}&official)/len(official) if arm!="none" and official else None)
        return dict(id=q["question_id"],category="abstention" if q["question_id"].endswith("_abs") else q["question_type"],
                    question=question,reference=q["answer"],arms=arms)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset",type=Path)
    args = parser.parse_args()
    data = args.dataset.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Unexpected oracle dataset revision")
    selected = {}
    for q in json.loads(data):
        category = "abstention" if q["question_id"].endswith("_abs") else q["question_type"]
        selected.setdefault(category,q)
    signature = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    result = json.loads(DEST.read_text()) if DEST.exists() else dict(dataset_sha256=SHA,runner_sha256=signature,planned=len(selected),cases=[])
    if result["runner_sha256"] != signature:
        raise ValueError("Existing predictions came from a different runner")
    for q in selected.values():
        if not any(r["id"]==q["question_id"] for r in result["cases"]):
            result["cases"].append(run_case(q))
            tmp = DEST.with_suffix(".tmp")
            tmp.write_text(json.dumps(result,ensure_ascii=False))
            tmp.replace(DEST)
            print(q["question_id"],"complete",flush=True)
