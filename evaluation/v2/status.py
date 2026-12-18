"""Read-only local progress check. Never print answers or model identifiers."""
from collections import Counter
import hashlib
import json

from .pilot import DATA, ROOT, add_modes, prepare, run_folder


def check(path, expected, digest):
    if path.is_symlink() or not path.is_file():
        return "invalid"
    try:
        with path.open(encoding="utf8") as stream:
            header = json.loads(next(stream))
            if header.get("data_sha256") != digest:
                return "other_data"
            if not header["model"]["digest"]:
                return "invalid"
            found = set()
            complete = False
            for line in stream:
                if complete:
                    return "invalid"
                row = json.loads(line)
                if row == {"complete": True}:
                    complete = True
                    continue
                key = (row["case"], row["arm"])
                if (key in found or key not in expected or row["finish"] != "stop"
                        or not isinstance(row["answer"], str) or not row["answer"].strip()):
                    return "invalid"
                found.add(key)
            if not complete:
                return "partial"
            return "complete" if found == expected else "invalid"
    except (StopIteration, ValueError, TypeError, AttributeError, KeyError, OSError):
        return "unreadable"


def main():
    data = DATA.read_bytes()
    cases = [json.loads(line) for line in data.splitlines()]
    expected = {(row["id"], arm) for row in cases for arm in prepare(row)}
    digest = hashlib.sha256(data).hexdigest()
    import argparse
    parser = argparse.ArgumentParser()
    add_modes(parser)
    root = run_folder(ROOT, parser.parse_args().think)
    counts = Counter(check(path, expected, digest) for path in root.glob("pilot-*.jsonl"))
    print("Pilot file counts (all revisions, including retries)", dict(counts))


if __name__ == "__main__":
    main()
