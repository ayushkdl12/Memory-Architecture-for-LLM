"""Run and audit the two development sets using the paired S0–S9 evaluator."""
import argparse
from collections import Counter
from functools import partial
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parent
DATA = {30: ROOT.parent/"phase3"/"untouched_holdout.json",
        150: ROOT.parent/"synthetic"/"test_cases.json"}
ARMS = tuple(f"S{i}" for i in range(10))


EXTRACTION_OPTIONS = dict(num_predict=512, num_ctx=4096, temperature=0, seed=42)


class BoundedExtraction:
    """Keep the application chat payload, with explicit limits and per-version accounting."""
    def __init__(self, llm):
        self.llm = llm
        self.stats = Counter()

    def complete_json(self, prompt, *, schema=None):
        from app.services.llm import _parse_json
        self.stats["calls"] += 1
        try:
            response = self.llm.http.post("/api/chat", timeout=120, json={
                "model": self.llm.chat_model, "stream": False, "format": schema or "json",
                "messages": [{"role": "user", "content": prompt}], "options": EXTRACTION_OPTIONS,
            })
            response.raise_for_status()
            result = response.json()
            if result.get("done_reason") == "length":
                self.stats["cutoffs"] += 1
                raise RuntimeError("Extraction token limit")
            if not result.get("done") or result.get("done_reason") != "stop":
                raise RuntimeError("Incomplete extraction")
            return _parse_json(result["message"]["content"])
        except Exception:
            self.stats["failed"] += 1
            raise


def load(size):
    cases = json.loads(DATA[size].read_bytes())
    if len(cases) != size or [c["id"] for c in cases] != list(range(size)):
        raise ValueError("Unexpected development case IDs")
    return cases


def contains(text, value):
    return bool(value and re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text, re.I))


def verify(case, row):
    if (row["id"] != case["id"] or row["question"] != case["query"]
            or row["turns"] != case["turns"] or row["expected"] != case["expected"]
            or row["stale"] != case["stale"] or set(row["results"]) != set(ARMS)):
        raise ValueError("Case or arm mismatch")
    arms = row["results"]
    if (arms["S0"]["context"] or sorted(arms["S1"]["raw_ranked"]) != sorted(arms["S2"]["raw_ranked"])
            or len(arms["S7"]["context"].encode()) != len(arms["S9"]["context"].encode())):
        raise ValueError("Control mismatch")
    for result in arms.values():
        text = result["answer"]
        source = arms[result["generated_by"]]
        if (not text.strip() or len(result["context"].encode()) > 768
                or source["context"] != result["context"] or source["answer"] != text):
            raise ValueError("Invalid generation")
        stale = contains(text, case["stale"])
        correct = contains(text, case["expected"]) and not stale
        if (correct, stale) != (result["correct"], result["stale_mentioned"]):
            raise ValueError("Invalid saved score")


def summary(cases, rows):
    if len(cases) != len(rows):
        raise ValueError("Incomplete run")
    groups = {}
    for case, row in zip(cases, rows, strict=True):
        verify(case, row)
        for group in ("all", case["group"]):
            counts = groups.setdefault(group, Counter())
            counts["n"] += 1
            for version, stats in row.get("extraction_stats", {}).items():
                for key, value in stats.items():
                    counts[version+"_"+key] += value
            for arm, result in row["results"].items():
                counts[arm] += result["correct"]
                counts["stale_"+arm] += result["stale_mentioned"]
                counts["calls"] += result["generated_by"] == arm
            for other in ("S1", "S2", "S3", "S4", "S5"):
                diff = int(row["results"]["S6"]["correct"]) - int(row["results"][other]["correct"])
                counts["win_"+other] += diff > 0
                counts["loss_"+other] += diff < 0
    return groups


def save(path, obj):
    with NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as f:
        json.dump(obj, f, default=str)
    Path(f.name).replace(path)


def display(size, groups):
    print("SET", size, "S0 S1 S2 S3 S4 S5 S6 S7 S8 S9")
    for group, counts in groups.items():
        print(group, *(counts[a] for a in ARMS))
    all_rows = groups["all"]
    print("stale", *(all_rows["stale_"+a] for a in ARMS))
    print("S6 vs vector/V1 wins losses", *(all_rows[k+a] for a in ("S1", "S3")
                                               for k in ("win_", "loss_")))
    for version in ("v1", "v2"):
        print(version, "extraction calls / failures / cutoffs",
              *(all_rows[version+"_"+k] for k in ("calls", "failed", "cutoffs")))
    print("Verified", size, "cases. Reader calls", all_rows["calls"], flush=True)


def run(size, folder, identity, evaluate):
    cases = load(size)
    folder.mkdir(exist_ok=True)
    if folder.resolve() != folder:
        raise ValueError("Redirected output")
    manifest = dict(identity, data_sha256=hashlib.sha256(DATA[size].read_bytes()).hexdigest())
    path = folder/"manifest.json"
    if path.exists():
        if json.loads(path.read_bytes()) != manifest:
            raise ValueError("Run identity changed. Choose a new run name.")
    elif evaluate is None or any(folder.iterdir()):
        raise ValueError("Missing manifest")
    else:
        save(path, manifest)
    for case in cases:
        path = folder/f"case-{case['id']:03}.json"
        if not path.exists():
            if evaluate is None:
                print(size, "partial", case["id"], flush=True)
                return
            row = evaluate(case)
            verify(case, row)
            save(path, row)
            print(size, "saved", case["id"]+1, flush=True)
    files = sorted(folder.glob("case-*.json"))
    groups = summary(cases, [json.loads(f.read_bytes()) for f in files])
    if evaluate is not None:
        save(folder/"summary.json", groups)
    display(size, groups)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--bounded", action="store_true", help="Seed and limit extraction to 512 tokens")
    parser.add_argument("--use-eval-db", action="store_true", help="Use memory_eval_v2 with the configured local PostgreSQL login")
    parser.add_argument("--size", type=int, choices=DATA, action="append")
    args = parser.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]+", args.name):
        parser.error("Use a short local run name")
    folder = ROOT/"local-runs"/("development-"+args.name)
    if folder.resolve() != folder:
        raise ValueError("Redirected run directory")
    evaluate = None
    if not args.report:
        from .desktop_check import main as preflight
        from evaluation.grounding.experiment_v2 import evaluate, settings, make_url, MODEL
        db = make_url(settings.database_url)
        if args.use_eval_db:
            db = db.set(database="memory_eval_v2")
            settings.database_url = db.render_as_string(hide_password=False)
        if db.host not in ("127.0.0.1", "localhost", None) or db.database != "memory_eval_v2":
            raise SystemExit("Use the dedicated local memory_eval_v2 database")
        if settings.llm_provider != "ollama" or settings.ollama_base_url not in (
                "http://127.0.0.1:11434", "http://localhost:11434"):
            raise SystemExit("Local Ollama required")
        settings.ollama_chat_model = MODEL
        settings.ollama_embed_model = "all-minilm"
        info = preflight()
        chosen = {m["tag"]:m["digest"] for m in info["models"] if
                  (m["tag"] == MODEL and m["reader_candidate"]) or
                  (m["tag"] == "all-minilm:latest" and "embedding" in m["capabilities"])}
        if len(chosen) != 2:
            raise SystemExit("Local Llama 3.2 3B and all-minilm required")
        subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "backend/app", "evaluation"],
                       cwd=ROOT.parents[1], check=True)
        identity = dict(commit=info["commit"], ollama=info["version"], models=chosen,
                        seed=42, num_ctx=4096, num_predict=512, evidence_bytes=768)
        if args.bounded:
            identity["extraction"] = EXTRACTION_OPTIONS
            evaluate = partial(evaluate, extraction_factory=BoundedExtraction)
        folder.mkdir(exist_ok=True)
    for size in args.size or DATA:
        dest = folder/str(size)
        if args.report:
            if not (dest/"manifest.json").exists():
                print(size, "not started")
                continue
            identity = json.loads((dest/"manifest.json").read_bytes())
        run(size, dest, identity, evaluate)


if __name__ == "__main__":
    main()
