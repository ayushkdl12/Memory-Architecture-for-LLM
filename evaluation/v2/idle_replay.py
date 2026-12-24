"""Queue one verified end-to-end replay on an idle Windows NVIDIA desktop."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import time

from .development import ROOT, save
from .desktop_check import request
from .end_to_end import BASE, DATA
from .longmem_replay import digest, read
from .full_history import ARMS, summarize

RUNS = ROOT / "local-runs"
REPO = ROOT.parents[1]


def git(*args):
    return sp.check_output(["git", *args], cwd=REPO, text=True).strip()


def verify_checkout(commit):
    if git("rev-parse", "HEAD") != commit or git("status", "--porcelain"):
        raise RuntimeError("Revision or working tree changed")


def seed(source, target, commit):
    manifest = read(source / "manifest.json")
    if (source.name != "e2e-" + manifest["commit"][:10] or manifest["commit"] == commit
            or manifest["dataset"] != DATA or manifest["previous"] != BASE
            or len(set(manifest["ids"])) != 133 or len(manifest["ids"]) != 133
            or read(source / "summary.json")["all"]["n"] != 133
            or len(list(source.glob("case-*.json"))) != 399):
        raise ValueError("Expected a complete prior run")
    for name in ("longmemeval_s_cleaned.json", "external1219/manifest.json", "fresh1219/manifest.json"):
        src, dst = source.parent / name, target.parent / name
        if dst.resolve() != dst or src.resolve() != src:
            raise ValueError("Redirected input")
        if name.endswith("cleaned.json") and digest(src) != DATA:
            raise ValueError("Dataset mismatch")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            with dst.open("xb") as output:
                output.write(src.read_bytes())
        if digest(dst) != digest(src):
            raise ValueError("Conflicting input")
    manifest["commit"] = commit
    path = target / "manifest.json"
    if not path.exists():
        if target.exists() and any(target.iterdir()):
            raise RuntimeError("Unidentified output")
        target.mkdir(exist_ok=True)
        save(path, manifest)
    if read(path) != manifest:
        raise RuntimeError("Refusing to mix checkpoints")
    cache = target / "requests"
    cache.mkdir(exist_ok=True)
    count = 0
    for entry in (source / "requests").glob("*.cache"):
        dest = cache / entry.name
        if dest.exists() or not re.fullmatch(r"[a-f0-9]{64}\.cache", entry.name):
            continue
        try:
            obj = read(entry)
        except ValueError:
            continue
        if (isinstance(obj, dict) and isinstance(obj.get("retry"), bool)
                and isinstance(obj.get("rows"), list) and all(isinstance(r, dict) for r in obj["rows"])):
            save(dest, obj)
            count += 1
    return count


def idle(blockers):
    # Check the named workload, competing evaluators and new training processes.
    query = """$ErrorActionPreference='Stop'
    Get-CimInstance Win32_Process | Where-Object {
      $_.Name -match '^(pythonw?|torchrun|accelerate)([0-9.]*)[.]exe$' -and
      ($_.CommandLine -match 'evaluation[.]v2[.]end_to_end|train|torchrun|accelerate' -or
       -not $_.CommandLine -or $_.ProcessId -in @(%s))
    } | Select-Object -ExpandProperty ProcessId""" % ",".join(map(str, blockers))
    if sp.check_output(["powershell.exe", "-NoProfile", "-Command", query], text=True, timeout=25).strip():
        return False
    result = sp.check_output(["nvidia-smi", "--query-gpu=utilization.gpu,memory.free,memory.total",
                              "--format=csv,noheader,nounits"], text=True, timeout=15)
    load, free, total = map(int, result.strip().split(","))
    return load <= 8 and free >= total * 0.85 and not request("ps")["models"]


@contextmanager
def exclusive(path):
    import msvcrt
    with path.open("a+b") as handle:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        yield


def compare(original, fixed, target):
    """Score the candidate against same-run baselines and both archived V2 versions."""
    manifest = read(target/"manifest.json")
    ids = manifest["ids"]
    questions = {q["question_id"]: q for q in read(target.parent/"longmemeval_s_cleaned.json")}
    result = {}
    records = []
    for folder in (original, fixed, target):
        other = read(folder/"manifest.json")
        if dict(other, commit=manifest["commit"]) != manifest:
            raise ValueError("Different run protocols")
        rows = []
        for i, key in enumerate(ids):
            arms = {}
            for arm in ARMS:
                obj = read(folder/f"case-{i:03d}-{arm}.json")
                if obj["id"] != key or obj["arm"] != arm:
                    raise ValueError("Unpaired record")
                arms[arm] = obj["result"]
            rows.append(arms)
        if dict(n=len(ids), **summarize([(questions[k], r) for k, r in zip(ids, rows)])) != read(folder/"summary.json")["all"]:
            raise ValueError("Archived score mismatch")
        records.append(rows)
    result["commits"] = [read(p/"manifest.json")["commit"] for p in (original, fixed, target)]
    for label, exclude in (("all", set()), ("outside_prior", set(manifest["overlap"])),
                           ("strict", set(manifest["overlap"]) | set(ids[:17]))):
        idx = [i for i, key in enumerate(ids) if key not in exclude]
        paired = [(questions[ids[i]], records[2][i]) for i in idx]
        # Reuse the existing paired scorer on copies in memory only.
        archived = [(q, dict(V1=records[0][i]["Current"], Previous=records[1][i]["Current"],
                             Current=r["Current"])) for i, (q, r) in zip(idx, paired)]
        scores = summarize(archived)
        result[label] = dict(n=len(idx), candidate_run=summarize(paired),
                             current=scores["V1"], fixed=scores["Previous"],
                             vs_current=scores["vsV1"], vs_fixed=scores["vsPrevious"],
                             changed_from_fixed={a: sum(records[1][i][a]["answer"] != records[2][i][a]["answer"]
                                                        for i in idx) for a in ARMS[:2]})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("source", type=Path)
    parser.add_argument("--wait-pid", action="append", type=int, required=True)
    parser.add_argument("--original", type=Path)
    args = parser.parse_args()
    verify_checkout(args.commit)
    target = RUNS / ("e2e-" + args.commit[:10])
    source = args.source.absolute()
    if any(p.resolve() != p for p in (source, source/"requests", target, target/"requests")):
        raise RuntimeError("Redirected run directory")
    RUNS.mkdir(exist_ok=True)
    queue = RUNS / ("queue-" + args.commit[:10])
    queue.mkdir(exist_ok=True)

    def status(message):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + message
        print(line, flush=True)
        (queue/"STATE.txt").write_text(line, encoding="utf8")

    with exclusive(RUNS/"replay.lock"):
        status("Preparing private inputs")
        count = seed(source, target, args.commit)
        status(f"Seeded {count} successful requests. Waiting for GPU")
        ready = 0
        while ready < 5:
            try:
                ready = ready + 1 if idle(args.wait_pid) else 0
            except (OSError, sp.SubprocessError, ValueError, KeyError, RuntimeError) as exc:
                ready = 0
                status("GPU check unavailable " + type(exc).__name__)
            else:
                status(f"Idle samples {ready}/5")
            if ready < 5:
                time.sleep(30)
        env = dict(os.environ, PYTHONPATH=str(REPO/"backend"), PYTHONUTF8="1")
        for flags, log in [([], "run.log"), (["--report"], "verify.log")]:
            verify_checkout(args.commit)
            status("Running " + log)
            with (queue/log).open("a", encoding="utf8") as stream:
                sp.run([sys.executable, "-B", "-u", "-m", "evaluation.v2.end_to_end", *flags],
                       cwd=REPO, env=env, stdout=stream, stderr=sp.STDOUT, check=True)
        if len(list(target.glob("case-*.json"))) != 399 or read(target/"summary.json")["all"]["n"] != 133:
            raise RuntimeError("Incomplete evaluation")
        if args.original:
            status("Comparing verified runs")
            save(queue/"comparison.json", compare(args.original, source, target))
        status("Verified 133 histories and 399 answers")


if __name__ == "__main__":
    main()
