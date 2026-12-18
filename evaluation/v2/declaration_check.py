"""Development coverage only. Synthetic timestamps encode turn order, not real dates."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json

from backend.app.services.declarations_v2 import SINGLE, Turn, extract
from .evidence import pack_at
from .pilot import ROOT


def coverage(rows):
    counts = Counter()
    start = datetime(2000, 1, 1, tzinfo=timezone.utc)
    for case in rows:
        turns = [Turn("user", str(i), "user", text, start + timedelta(seconds=i))
                 for i, text in enumerate(case["turns"])]
        events, pending = extract(turns, "user")
        counts["events"] += len(events)
        counts["unresolved_turns"] += len(pending)
        now = turns[-1].recorded_at
        try:
            _, omitted = pack_at(events, "user", SINGLE, as_of=now, known_at=now)
        except ValueError:
            counts["conflict_cases"] += 1
            continue
        counts["omitted_units"] += len(omitted)
        counts["no_match" if not events else "partial" if pending else "all_matched"] += 1
    return dict(counts)


if __name__ == "__main__":
    inputs = ROOT.parent / "phase3b" / "runs" / "dev_blinded_inputs.json"
    print("Rule coverage only", coverage(json.loads(inputs.read_text(encoding="utf8"))))
