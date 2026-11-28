"""Replay deterministic ingestion, ranking and retention in an isolated PostgreSQL DB.

Set DATABASE_URL to an empty disposable DB. No application rows are committed.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
from run import ROOT, OUT, embed, ollama

if "DATABASE_URL" not in os.environ:
    raise SystemExit("Set DATABASE_URL to a disposable PostgreSQL database.")
sys.path[:0] = [str(ROOT/"backend"), str(ROOT/"backend/scripts")]
from sqlalchemy import select
from app.database import SessionLocal
from app.models import ChatSession, MemoryAtom, Message
from app.demo import get_or_create_demo_user
from app.services.temporal import TemporalManager
from app.services.retention import auto_archive, archive_idle_sessions
from app.services.retrieval import RetrievalEngine
from app.services.context import assemble_memory_context
from ingest_locomo import fallback_atoms, parse_datetime
from gen_knowledge_graph import extract_locomo_sample

class IndexedVectors:
    """Normalized cosine index over the active atoms in one conversation."""
    def __init__(self, atoms, vectors, queries):
        self.ids = [str(a.memory_id) for a in atoms]
        self.matrix = np.asarray([vectors[a.content] for a in atoms])
        self.queries = queries

    def embed(self, texts):
        return [self.queries[q] for q in texts]

    def query(self, embedding, top_k):
        if not self.ids:
            return []
        scores = self.matrix @ embedding
        return [dict(memory_id=self.ids[i], score=float(scores[i]))
                for i in np.argsort(-scores, kind="stable")[:top_k]]

def replay(conv, questions, qa, output):
    sample = extract_locomo_sample(conv=conv, write_cache=False)
    with SessionLocal() as db:
        if db.scalar(select(ChatSession).limit(1)):
            raise RuntimeError("Use a disposable database without chat sessions")
        uid = get_or_create_demo_user(db).user_id
        for session in sample["sessions"]:
            dt = parse_datetime(session["datetime"])
            chat = ChatSession(user_id=uid, title="LoCoMo "+conv+" "+session["id"], updated_at=dt)
            db.add(chat)
            db.flush()
            msg = Message(session_id=chat.session_id, role="user", content=session["turns"][0]["text"])
            db.add(msg)
            db.flush()
            incoming = fallback_atoms(session, sample["speaker_a"], sample["speaker_b"])
            TemporalManager(db).process_atoms(uid,chat.session_id,msg.message_id,incoming)
        active = select(MemoryAtom).where(MemoryAtom.user_id==uid,MemoryAtom.is_active.is_(True))
        atoms = db.scalars(active).all()
        contents = sorted({a.content for a in atoms})
        vectors = dict(zip(contents, embed(contents)))
        texts = [q["question"] for q in questions]
        queries = dict(zip(texts, embed(texts)))
        evidence = {}
        for ses in qa["observation"].values():
            for observations in ses.values():
                for content, *refs in observations:
                    evidence.setdefault(content,set()).update(str(ref) for ref in refs)
        before = {}
        for phase in ["before","after"]:
            if phase == "after":
                now = datetime.now(timezone.utc) + timedelta(days=3)
                auto_archive(db,now)
                archive_idle_sessions(db,now)
            atoms = db.scalars(active).all()
            index = IndexedVectors(atoms,vectors,queries)
            engine = RetrievalEngine(db,index,index)
            # Roll back access counters and logs to keep test questions out of retention decisions.
            savepoint = db.begin_nested()
            for q in questions:
                result = engine.retrieve(uid,q["question"])
                context, included = assemble_memory_context(result)
                qid = q["question_id"]
                previous = before.get(qid)
                if previous and previous[0] == context:
                    prediction = previous[1]
                else:
                    prompt = ("Use the memory below to answer the question. Choose one letter.\n" + context
                              + "\nQuestion: "+q["question"]+"\n"
                              + "\n".join(f"{chr(65+i)}. {v}" for i,v in enumerate(q["choices"])))
                    ans = ollama("generate",model="llama3.2:3b",prompt=prompt,stream=False,
                                 options={"temperature":0,"seed":42,"num_predict":4},
                                 format={"type":"string","enum":list("ABCDEFGHIJ")})["response"].strip().strip('"')
                    prediction = ord(ans)-65 if ans in list("ABCDEFGHIJ") else None
                if phase == "before":
                    before[qid]=(context,prediction)
                record = dict(id=qid,phase=phase,active=len(atoms),type=q["question_type"],
                              gold=q["correct_choice_index"],prediction=prediction,
                              evidence_by_atom=[sorted(evidence.get(r["atom"].content,())) for r in result],
                              injected=len(included))
                print(json.dumps(record),file=output,flush=True)
            savepoint.rollback()
        print(conv,"finished",flush=True)

if __name__ == "__main__":
    groups = {}
    for line in open(sys.argv[1]):
        item=json.loads(line)
        groups.setdefault(item["question_id"].split("_q")[0],[]).append(
            {k:item[k] for k in ("question","question_type","question_id","choices","correct_choice_index")})
    path=OUT/"replay_predictions.jsonl"
    raw=json.loads((ROOT/"data/locomo10.json").read_text())
    for sample in raw:
        conv=sample["sample_id"]
        # Publish both paired conditions together so interrupted conversations can be retried.
        part=path.with_suffix(".partial")
        if path.exists() and any(json.loads(s)["id"].startswith(conv+"_") for s in path.read_text().splitlines()):
            continue
        with part.open("w") as out:
            replay(conv,groups[conv],sample,out)
        with path.open("a") as out:
            out.write(part.read_text())
        part.unlink()
