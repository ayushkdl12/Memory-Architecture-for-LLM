"""Replay current V2 against a frozen three-arm LongMemEval oracle sample.

Read only user turns, in the same order as the original run. Reuse the saved
baseline predictions and identical bounded extraction requests. Keep labels
out of inference and score only after the last complete checkpoint.
"""
import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import statistics
import subprocess

from .development import BoundedExtraction, EXTRACTION_OPTIONS, ROOT, contains, save

DATA_SHA = "821a2034d219ab45846873dd14c14f12cfe7776e73527a483f9dac095d38620c"
PREVIOUS = "7c22fbb36ccde4d6b6343999b73afd35c481a636"
BASELINES = ("V1", "Old", "New")
ARMS = (*BASELINES, "Plain", "Revised")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def inputs(q):
    sessions = sorted(zip(q["haystack_dates"], q["haystack_sessions"], strict=True),
                      key=lambda row: row[0])
    return [t["content"] for _, turns in sessions for t in turns if t["role"] == "user"]


class ReplayProvider(BoundedExtraction):
    def __init__(self, llm, baseline, output):
        super().__init__(llm)
        self.baseline = baseline
        self.output = output

    def complete_json(self, prompt, *, schema=None):
        key = sha256(json.dumps([prompt, schema], sort_keys=True).encode()).hexdigest()
        path = self.baseline / (key + ".cache")
        if not path.exists():
            path = self.output / path.name
        if not path.exists():
            try:
                result = dict(value=super().complete_json(prompt, schema=schema))
            except Exception as err:
                if str(err) != "Extraction token limit":
                    raise
                result = dict(error="RuntimeError", cutoff=True)
            save(path, result)
        else:
            self.stats["reused"] += 1
        self.stats["requests"] += 1
        result = read(path)
        if "error" in result:
            self.stats["discarded"] += 1
            raise RuntimeError("Incomplete extraction")
        return deepcopy(result["value"])


def evaluate(history, question, provider):
    from evaluation.grounding import experiment_v2 as e
    from app.database import SessionLocal

    worker = e.MemoryExtractorV2(provider)
    candidates = [worker.extract(text, "user: " + history[i-1] if i else "")
                  for i, text in enumerate(history)]
    llm = provider.llm
    with SessionLocal() as db:
        uid, active = e.ingest(db, history, candidates, e.TemporalManagerV2)
        texts = list(dict.fromkeys(a.content for a in active))
        vectors = dict(zip(texts, llm.embed(texts), strict=True)) if texts else {}
        index = e.IndexedVectors(active, vectors, {question: llm.embed([question])[0]})
        items = e.RetrievalEngineV2(db, index, index).retrieve(uid, question, top_k=8)
        block, kept = e.assemble_v2_context(items, question, byte_budget=e.BUDGET)
        evidence = dict(active=len(active), ranked=len(items), included=len(kept),
                        values=[a.value for a in active], context=block,
                        sources=[r["atom"].source_quote for r in kept], stats=provider.stats)
    answer, _, _ = e.answer(block, question)
    # Hold evidence selection and order fixed to isolate the reader cue.
    plain = block
    if block.startswith("User history (oldest to newest). "):
        plain = "User history (oldest to newest).\n" + block.partition("\n")[2]
    plain_answer = answer if block == plain else e.answer(plain, question)[0]
    return dict(evidence, answer=answer, plain=dict(context=plain, answer=plain_answer))


def metrics(record, reference):
    answer, context = record["answer"], record["context"]
    if "error" in record and not answer and not context:
        return dict(f1=0.0, exact=False, phrase=False, unknown=False, empty=True,
                    coverage=False, failed=True)
    if not answer.strip() or len(context.encode()) > 768 or "error" in record:
        raise ValueError("Invalid checkpoint")
    def words(s):
        return re.findall(r"\w+", s.casefold())
    a, b = words(answer), words(reference)
    if not b:
        raise ValueError("Missing reference")
    common = sum((Counter(a) & Counter(b)).values())
    return dict(f1=2*common/(len(a)+len(b)), exact=a == b, phrase=contains(answer, reference),
                unknown=contains(answer, "Unknown"), empty=not context,
                coverage=contains(context, reference), failed=False)


def summarize(rows):
    results = {}
    for group in ["all", *dict.fromkeys(row["group"] for row in rows)]:
        subset = [row for row in rows if group == "all" or row["group"] == group]
        results[group] = {}
        for arm in ARMS:
            scores = [row[arm] for row in subset]
            results[group][arm] = [
                round(100 * statistics.mean(s["f1"] for s in scores), 2),
                *(sum(s[k] for s in scores) for k in ("exact", "phrase", "unknown", "empty", "coverage", "failed"))
            ]
    for other in ARMS[:-1]:
        diff = [r["Revised"]["f1"] - r[other]["f1"] for r in rows]
        rng = random.Random(42)
        boot = sorted(100*sum(rng.choices(diff, k=len(diff)))/len(diff) for _ in range(10000))
        results["vs_"+other] = [sum(d > 0 for d in diff), sum(d < 0 for d in diff),
                                round(100*statistics.mean(diff), 2), round(boot[250], 2),
                                round(boot[9749], 2)]
    return results


def prepare(manifest):
    from .desktop_check import main as preflight
    from evaluation.grounding import experiment_v2 as e

    info = preflight()
    db = e.make_url(e.settings.database_url)
    if (db.host not in ("localhost", "127.0.0.1", None)
            or e.settings.llm_provider != "ollama"
            or e.settings.ollama_base_url not in ("http://localhost:11434", "http://127.0.0.1:11434")):
        raise ValueError("Only local PostgreSQL and Ollama supported")
    e.settings.database_url = db.set(database="memory_eval_v2").render_as_string(hide_password=False)
    e.settings.ollama_chat_model = e.MODEL
    e.settings.ollama_embed_model = "all-minilm"
    from app.database import engine
    if engine.url.database != "memory_eval_v2":
        raise ValueError("Unexpected database")
    models = {m["tag"]: m["digest"] for m in info["models"]
              if m["tag"] in (e.MODEL, "all-minilm:latest")}
    if len(models) != 2 or models != manifest["models"]:
        raise ValueError("Model mismatch")
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "backend/app", "evaluation/v2",
                    "evaluation/grounding"], cwd=ROOT.parents[1], check=True)
    return info["commit"], e.get_llm()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    root = ROOT/"local-runs"
    if not all(re.fullmatch(r"[a-zA-Z0-9_-]+", x) for x in (args.baseline, args.name)):
        parser.error("Local names only")
    base = root/args.baseline
    out = root/("replay-"+args.name)
    if base == out or base.resolve() != base or out.resolve() != out:
        raise ValueError("Invalid directories")
    manifest = read(base/"manifest.json")
    keys = manifest["ids"]
    if (manifest["head"] != PREVIOUS or manifest["options"] != EXTRACTION_OPTIONS
            or manifest["old"] != "591ae52bbf77678c368268881ae37420d134db7e"
            or digest(base/"oracle.json") != DATA_SHA or manifest["data"] != DATA_SHA
            or digest(base/"compare30.py") != manifest["runner"]
            or digest(base/"sample30.py") != manifest["sample"]
            or len(set(keys)) != len(keys) or len(keys) != 30):
        raise ValueError("Baseline identity mismatch")
    data = {q["question_id"]: q for q in read(base/"oracle.json")}
    paths = [base/f"case-{i:02d}.json" for i in range(len(keys))]
    previous = [read(p) for p in paths]
    if any(r["id"] != k or set(r["arms"]) != set(BASELINES)
           for k, r in zip(keys, previous, strict=True)):
        raise ValueError("Incomplete or mismatched baseline")
    target = out/"manifest.json"
    identity = dict(baseline=digest(base/"manifest.json"), cases=[digest(p) for p in paths],
                    runner=digest(Path(__file__)), ids=keys)
    if args.report:
        identity["commit"] = read(target)["commit"]
    else:
        identity["commit"], llm = prepare(manifest)
        out.mkdir(exist_ok=True)
    if target.exists():
        if read(target) != identity:
            raise ValueError("Run changed. Use a new name.")
    elif any(out.iterdir()):
        raise ValueError("Missing run manifest")
    else:
        save(target, identity)
    for i, key in enumerate(keys):
        path = out/f"case-{i:02d}.json"
        if not path.exists() and not args.report:
            q = data[key]
            result = evaluate(inputs(q), q["question"], ReplayProvider(llm, base, out))
            save(path, dict(id=key, result=result))
            print("Saved", i+1, "of", len(keys), flush=True)
        if read(path)["id"] != key:
            raise ValueError("Unexpected case")
    rows, stats = [], Counter()
    for i, key in enumerate(keys):
        q = data[key]
        current = read(out/f"case-{i:02d}.json")["result"]
        stats.update(current["stats"])
        arms = dict(previous[i]["arms"], Plain=current["plain"], Revised=current)
        scores = {a: metrics(r, str(q["answer"])) for a, r in arms.items()}
        rows.append(dict(id=key, group=q["question_type"], **scores))
    summary = summarize(rows)
    if not args.report:
        save(out/"scores.json", rows)
        save(out/"summary.json", summary)
    elif read(out/"scores.json") != rows or read(out/"summary.json") != summary:
        raise ValueError("Saved scores differ")
    print("F1 exact phrase unknown empty coverage failed")
    for group, scores in summary.items():
        if group.startswith("vs_"):
            print(group, *scores)
        else:
            for arm in ARMS:
                print(group[:4], arm, *scores[arm])
    print("Verified", len(rows), dict(stats))


if __name__ == "__main__":
    main()
