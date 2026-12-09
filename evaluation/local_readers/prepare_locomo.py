"""Prepare equal-budget LoCoMo contexts, one seeded example per conversation and type."""
import json
import os
import random
import sys
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
if os.environ.get("DATABASE_URL") != "postgresql+psycopg2:///memory_eval_followup_20261201":
    raise SystemExit("Set DATABASE_URL to the isolated evaluation database")
sys.path.insert(0, str(ROOT/"evaluation/locomo"))
from replay import (SessionLocal, ChatSession, MemoryAtom, Message, get_or_create_demo_user,
                    TemporalManager, select, extract_locomo_sample, parse_datetime, fallback_atoms,
                    IndexedVectors, embed, RetrievalEngine, assemble_memory_context)


def contexts(conv, questions):
    sample = extract_locomo_sample(conv=conv, write_cache=False)
    turns = {}
    with SessionLocal() as db:
        if db.scalar(select(ChatSession).limit(1)) or db.scalar(select(MemoryAtom).limit(1)):
            raise RuntimeError("Use an empty evaluation database")
        uid = get_or_create_demo_user(db).user_id
        for session in sample["sessions"]:
            chat = ChatSession(user_id=uid, title=session["id"], updated_at=parse_datetime(session["datetime"]))
            db.add(chat)
            db.flush()
            msg = Message(session_id=chat.session_id, role="user", content=session["turns"][0]["text"])
            db.add(msg)
            db.flush()
            atoms = fallback_atoms(session, sample["speaker_a"], sample["speaker_b"])
            TemporalManager(db).process_atoms(uid, chat.session_id, msg.message_id, atoms)
            for turn in session["turns"]:
                turns[turn["dia_id"]] = f'{session["datetime"]} {turn["speaker"]}: {turn["text"]}'
        active = db.scalars(select(MemoryAtom).where(MemoryAtom.is_active.is_(True))).all()
        texts = sorted({a.content for a in active} | {q["question"] for q in questions})
        vectors = dict(zip(texts, embed(texts)))
        index = IndexedVectors(active, vectors, vectors)
        engine = RetrievalEngine(db, index, index)
        for q in questions:
            with db.begin_nested() as savepoint:
                block, _ = assemble_memory_context(engine.retrieve(uid, q["question"]))
                savepoint.rollback()
            raw = "\n".join(turns[i] for i in q["retrieved"])
            blocks = {arm:s.encode()[:768].decode(errors="ignore") for arm,s in
                      [("none",""), ("vector",raw), ("architecture",block)]}
            options = "\n".join(f"{chr(65+i)}. {s}" for i,s in enumerate(q["choices"]))
            yield dict(id=q["id"], category=q["type"], question=q["question"]+"\n"+options,
                       reference=chr(65+q["gold"]), contexts=blocks)


if __name__ == "__main__":
    public = ROOT/"frontend/public"
    traces = json.loads((public/"locomo-traces.json").read_text())["cases"]
    groups = defaultdict(lambda: defaultdict(list))
    for row in json.loads((public/"locomo-comparison.json").read_text())["questions"]:
        groups[row["id"].split("_q")[0]][row["type"]].append(row)
    results = []
    for conv, categories in groups.items():
        selected = [random.Random(conv+t).choice(rows) for t, rows in sorted(categories.items())]
        for q in selected:
            q["retrieved"] = traces[q["id"]]["vector"]
        results.extend(contexts(conv, selected))
        print(conv, len(results), flush=True)
    (OUT/"locomo_contexts.json").write_text(json.dumps(results,indent=2)+"\n")
