"""Paired full-history retrieval and reader test on LongMemEval S.

Use one event per turn for every arm, including assistant suggestions flagged
as unconfirmed. This controls extraction and temporal writes. Never use support
annotations to build the index, rank, pack or generate.
"""
import argparse
from datetime import datetime, timedelta, timezone
import random
from statistics import mean
import subprocess
from types import ModuleType
from uuid import uuid4

from .development import ROOT, save
from .longmem_replay import digest, metrics, prepare, read

DATA = "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442"
BASE = "45b29275477fc39d3b8ce486048a7fdbede10d17"
ARMS = ("V1", "Previous", "Current")


def previous():
    # Load both modules from the same fixed commit, including the old query regex.
    modules = []
    for name in ("retrieval_v2", "context_v2"):
        path = f"backend/app/services/{name}.py"
        code = subprocess.check_output(["git", "show", BASE + ":" + path], cwd=ROOT)
        mod = ModuleType("app.services.previous_" + name)
        mod.__package__ = "app.services"
        if modules:
            line = b"from .retrieval_v2 import AGGREGATE_QUERY"
            if code.count(line) != 1:
                raise ValueError("Unexpected baseline")
            code = code.replace(line, b"")
            mod.AGGREGATE_QUERY = modules[0].AGGREGATE_QUERY
        exec(compile(code, path, "exec"), mod.__dict__)
        modules.append(mod)
    return modules[0].RetrievalEngineV2, modules[1].assemble_v2_context


def history(dates, sessions):
    for idx, (date, turns) in enumerate(zip(dates, sessions, strict=True)):
        time = datetime.strptime(date.split()[0] + " " + date.split()[-1],
                                 "%Y/%m/%d %H:%M").replace(tzinfo=timezone.utc)
        for j, turn in enumerate(turns):
            if turn["role"] not in ("user", "assistant"):
                raise ValueError("Unexpected speaker")
            user = turn["role"] == "user"
            text = ("" if user else "Assistant: ") + turn["content"]
            yield idx, time + timedelta(microseconds=j), user, text


def evaluate(llm, old, turns, question):
    from evaluation.grounding import experiment_v2 as e
    from app.database import SessionLocal

    uid = uuid4()
    sessions, atoms = {}, []
    for i, time, user, text in turns:
        sid = sessions.setdefault(i, uuid4())
        atoms.append(e.MemoryAtom(
            memory_id=uuid4(), user_id=uid, session_id=sid, valid_from=time,
            memory_type="EVENT", category="personal_report" if user else "dialogue",
            subject="user" if user else "assistant", attribute=str(len(atoms)),
            value=text, content=text, source_quote=text, is_confirmed=user,
        ))
    texts = list(dict.fromkeys(a.content for a in atoms))
    vectors = {}
    for start in range(0, len(texts), 32):
        batch = texts[start:start+32]
        vectors.update(zip(batch, llm.embed(batch), strict=True))
    index = e.IndexedVectors(atoms, vectors, {question: llm.embed([question])[0]})
    lookup = {sid: i for i, sid in sessions.items()}
    records = {}
    with SessionLocal() as db:  # always roll back the entire synthetic user
        db.add(e.User(user_id=uid, name="full history evaluation"))
        db.flush()
        db.add_all(e.ChatSession(user_id=uid, session_id=sid, title="history")
                   for sid in lookup)
        db.flush()
        db.add_all(atoms)
        db.flush()
        for name, (engine, render) in zip(ARMS, (
            (e.RetrievalEngine, None), old, (e.RetrievalEngineV2, e.assemble_v2_context)
        ), strict=True):
            items = engine(db, index, index).retrieve(uid, question, top_k=8)
            if not items or not any(r["score"] for r in items):
                raise RuntimeError("No semantic hits")
            block, kept = (render(items, question, byte_budget=e.BUDGET)
                           if render else e.pack_memory(items))
            records[name] = dict(context=block, sessions=[
                lookup[r["atom"].session_id] for r in kept
            ])
    for record in records.values():
        record["answer"] = e.answer(record["context"], question)[0]
    return records


def summarize(pairs):
    scores = {a: [] for a in ARMS}
    for q, records in pairs:
        targets = set(q["answer_session_ids"])
        for arm in ARMS:
            row = records[arm]
            hits = {q["haystack_session_ids"][i] for i in row["sessions"]}
            score = metrics(row, str(q["answer"]))
            score["all_support"] = bool(targets) and targets <= hits
            scores[arm].append(score)
    result = {}
    for arm, rows in scores.items():
        result[arm] = [round(100 * mean(s["f1"] for s in rows), 2),
                       *(sum(s[k] for s in rows) for k in ("exact", "unknown", "empty", "all_support"))]
    for arm in ARMS[:-1]:
        delta = [a["f1"] - b["f1"] for a, b in zip(scores["Current"], scores[arm], strict=True)]
        rng = random.Random(42)
        samples = sorted(100 * sum(rng.choices(delta, k=len(delta))) / len(delta)
                         for _ in range(10000))
        result["vs" + arm] = [sum(x > 0 for x in delta), sum(x < 0 for x in delta),
                              round(100 * mean(delta), 2), round(samples[250], 2),
                              round(samples[9749], 2)]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    root = ROOT / "local-runs"
    data = root / "longmemeval_s_cleaned.json"
    if digest(data) != DATA:
        raise ValueError("Expected pinned LongMemEval S cleaned release")
    questions = [q for q in read(data) if q["question_type"] == "multi-session"]
    ids = [q["question_id"] for q in questions]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate case")
    baseline = read(root / "external1219" / "manifest.json")
    seen = set(baseline["ids"]) | set(read(root / "fresh1219" / "manifest.json")["ids"])
    seen.update(c["id"] for c in read(ROOT.parents[1]/"frontend/public/longmemeval-pilot.json")["cases"])
    commit, llm = prepare(baseline)
    old = previous()
    out = root / ("full-" + commit[:10])
    if out.resolve() != out:
        raise ValueError("Redirected output")
    manifest = dict(commit=commit, previous=BASE, dataset=DATA, ids=ids,
                    models=baseline["models"], overlap=sorted(set(ids) & seen))
    if not args.report:
        out.mkdir(exist_ok=True)
        if not any(out.iterdir()):
            save(out/"manifest.json", manifest)
    if read(out/"manifest.json") != manifest:
        raise ValueError("Run mismatch")
    pairs = []
    for i, q in enumerate(questions):
        path = out / f"case-{i:03d}.json"
        if not path.exists() and not args.report:
            turns = history(q["haystack_dates"], q["haystack_sessions"])
            result = evaluate(llm, old, turns, q["question"])
            save(path, dict(id=ids[i], records=result))
            print("Saved", i+1, "of", len(ids), flush=True)
        row = read(path)
        if row["id"] != ids[i] or set(row["records"]) != set(ARMS):
            raise ValueError("Checkpoint mismatch")
        pairs.append((q, row["records"]))
    report = {}
    for label, subset in (("all", pairs), ("fresh", [p for p in pairs if p[0]["question_id"] not in seen])):
        report[label] = dict(n=len(subset), **summarize(subset))
        print(label, len(subset))
        for key, values in report[label].items():
            if key != "n":
                print(key, *values)
    if not args.report:
        save(out/"summary.json", report)
    if read(out/"summary.json") != report:
        raise ValueError("Summary mismatch")
    print("VERIFIED", len(ids), out.name)


if __name__ == "__main__":
    main()
