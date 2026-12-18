"""Run the frozen pilot sequentially on remaining local Windows readers."""
import argparse
import hashlib
import json
import subprocess
import sys

from .pilot import DATA, ROOT, add_modes, batch, execute_reader, options, prepare, preflight, run_folder
from .status import check


def remaining(info, folder, data):
    cases = [json.loads(line) for line in data.splitlines()]
    expected = {(row["id"], arm) for row in cases for arm in prepare(row)}
    digest = hashlib.sha256(data).hexdigest()
    finished = set()
    for path in folder.glob("pilot-*.jsonl"):
        if check(path, expected, digest) != "complete":
            continue
        with path.open(encoding="utf8") as stream:
            header = json.loads(next(stream))
        if (header.get("commit") == info["commit"] and header.get("options") == options(info.get("think"))
                and header.get("think") == info.get("think")
                and header.get("version") == info["version"]):
            finished.add(header["model"]["digest"])
    tags = []
    for model in info["models"]:
        if model["reader_candidate"] and model["digest"] not in finished:
            tags.append(model["tag"])
            finished.add(model["digest"])
    return tags


def main():
    if sys.platform != "win32":
        raise SystemExit("Windows desktop only")
    import msvcrt

    subprocess.run([sys.executable, "-m", "unittest", "discover", "-b", "-s", "evaluation/v2"],
                   check=True)
    parser = argparse.ArgumentParser()
    add_modes(parser)
    args = parser.parse_args()
    info = preflight()
    info["think"] = args.think
    folder = ROOT / "local-runs"
    with (folder / "desktop.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise SystemExit("Cannot lock the pilot. Check existing desktop jobs.")
        subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "$ErrorActionPreference='Stop'; "
                        "$jobs=Get-CimInstance Win32_Process | Where-Object { "
                        r"$_.Name -match '^(python(w|[0-9.]*)?|py)\.exe$' -and "
                        "$_.CommandLine -match 'evaluation[./\\\\]v2[./\\\\]pilot' }; "
                        "if ($jobs) {throw 'Pilot already running'}"], check=True)
        tags = remaining(info, run_folder(ROOT, args.think), DATA.read_bytes())
        if args.think is True:
            tags = [tag for tag in tags if any(m["tag"] == tag and "thinking" in m["capabilities"]
                                               for m in info["models"])]
        if tags:
            batch(tags, info, execute_reader)
        else:
            print("All candidate digests already complete for this revision.")


if __name__ == "__main__":
    main()
