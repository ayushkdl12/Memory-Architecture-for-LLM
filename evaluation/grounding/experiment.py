"""Compare raw excerpts, current atoms, and a hybrid under matched answer conditions."""
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
if not os.environ.get("DATABASE_URL", "").split("/")[-1].startswith("memory_eval_followup"):
    raise SystemExit("Set DATABASE_URL to a dedicated memory_eval_followup database")
sys.path.insert(0, str(ROOT/"evaluation/synthetic"))
from experiment import (ChatSession, IndexedVectors, MemoryAtom, MemoryExtractor, Message,
                        RetrievalEngine, SessionLocal, TemporalManager, assemble_memory_context,
                        embed, get_llm, select)
from app.demo import get_or_create_demo_user

MODEL = "llama3.2:3b"
BUDGET = 768


def answer(context, question):
    payload = dict(model=MODEL, stream=True,
                   prompt=f"Use current facts to answer briefly. If unavailable, answer Unknown.\nContext:\n{context}\nQuestion: {question}",
                   options=dict(temperature=0,seed=42,num_ctx=2048,num_predict=48))
    start = time.perf_counter()
    pieces = []
    first = None
    with urlopen(Request("http://localhost:11434/api/generate", data=json.dumps(payload).encode(),
                         headers={"Content-Type":"application/json"}),timeout=300) as response:
        for line in response:
            chunk = json.loads(line)
            if chunk.get("error"):
                raise RuntimeError(chunk["error"])
            if chunk.get("response"):
                pieces.append(chunk["response"])
                if first is None:
                    first = time.perf_counter()-start
    return "".join(pieces).strip(), first, time.perf_counter()-start


def evaluate(case):
    key, old_turn, new_turn, question, expected, stale = case
    turns = [old_turn, new_turn]
    with SessionLocal() as db:
        if db.scalar(select(ChatSession).limit(1)) or db.scalar(select(MemoryAtom).limit(1)):
            raise ValueError("Use an empty evaluation database")
        uid = get_or_create_demo_user(db).user_id
        extractor = MemoryExtractor(get_llm())
        captured = []
        start = time.perf_counter()
        for i, turn in enumerate(turns):
            chat = ChatSession(user_id=uid,title=f"Session {i+1}")
            db.add(chat)
            db.flush()
            msg = Message(session_id=chat.session_id,role="user",content=turn)
            db.add(msg)
            db.flush()
            # The previous session transcript is available to the vector index.
            # The extractor sees only the current session, as in a new live chat.
            candidates = extractor.extract(turn,"")
            captured.append(candidates)
            TemporalManager(db).process_atoms(uid,chat.session_id,msg.message_id,candidates)
        atoms = db.scalars(select(MemoryAtom).where(MemoryAtom.is_active.is_(True))).all()
        texts = list(dict.fromkeys(a.content for a in atoms))
        vectors = dict(zip(texts,embed(texts))) if texts else {}
        atom_ingest = time.perf_counter()-start
        start = time.perf_counter()
        excerpts = [f"Session {i+1}: {t}" for i,t in enumerate(turns)]
        raw_vectors = embed(excerpts)
        raw_ingest = time.perf_counter()-start
        order = ["none","raw","atoms","hybrid"]
        random.Random(key).shuffle(order)
        results = {}
        for arm in order:
            start = time.perf_counter()
            ranked = []
            raw = []
            block = ""
            if arm != "none":
                query = embed([question])[0]
                if arm in ("raw","hybrid"):
                    raw = [excerpts[i] for i in (raw_vectors @ query).argsort()[::-1][:8]]
                if arm in ("atoms","hybrid"):
                    with db.begin_nested() as sp:
                        index = IndexedVectors(atoms,vectors,{question:query})
                        retrieved = RetrievalEngine(db,index,index).retrieve(uid,question)
                        ranked = [r["atom"].value for r in retrieved]
                        block,_ = assemble_memory_context(retrieved)
                        sp.rollback()
                if arm=="hybrid":
                    quotes = [a.source_quote for a in atoms if a.value in ranked and a.source_quote]
                    block = block.encode()[:BUDGET//2].decode(errors="ignore")
                    block += "\n"+"\n".join(dict.fromkeys(raw+quotes))
                elif arm=="raw":
                    block = "\n".join(raw)
            block = block.encode()[:BUDGET].decode(errors="ignore")
            retrieval = time.perf_counter()-start
            reply,first,generation = answer(block,question)
            def has(text,term):
                return bool(re.search(r"(?<!\w)"+re.escape(term)+r"(?!\w)",text,re.I))
            results[arm] = dict(answer=reply,correct=has(reply,expected) and not has(reply,stale),
                                stale_mentioned=has(reply,stale),context=block,injected=has(block,expected),
                                ranked_values=ranked,raw_ranked=raw,
                                ttft_seconds=first+retrieval if first is not None else None,
                                total_seconds=retrieval+generation)
        return dict(id=key,question=question,expected=expected,stale=stale,turns=turns,captured=captured,
                    active=[dict(value=a.value,source_quote=a.source_quote) for a in atoms],
                    ingestion_seconds=dict(raw=raw_ingest,atoms=atom_ingest),results=results)


if __name__ == "__main__":
    cases = OUT/"cases.json"
    output = OUT/"results.jsonl"
    fingerprint = hashlib.sha256(cases.read_bytes()).hexdigest()
    completed = set()
    if output.exists():
        for line in output.read_text().splitlines():
            row = json.loads(line)
            if row["cases_sha256"]!=fingerprint:
                raise ValueError("Cases changed")
            completed.add(row["id"])
    for case in json.loads(cases.read_text()):
        if case[0] not in completed:
            result = evaluate(case)
            with output.open("a") as f:
                print(json.dumps(dict(cases_sha256=fingerprint,**result),default=str),file=f)
            print(case[0],flush=True)
