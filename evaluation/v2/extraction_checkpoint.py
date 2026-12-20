from datetime import datetime
from hashlib import sha256
import json

from .development import save, EXTRACTION_OPTIONS
from .compact_extraction import LIMITS


SCHEMA_VERSION = 2


def cached_extract(turns, model, v1, extract):
    turns = list(turns)
    key_data = [
        SCHEMA_VERSION,
        [(i, when.isoformat(), text, context) for i, when, text, context in turns],
        model.llm.chat_model,
        v1,
        LIMITS,
        EXTRACTION_OPTIONS,
    ]
    key = sha256(json.dumps(key_data, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()
    path = model.cache.parent / (key + ".extraction.json")

    def checksum(atoms):
        payload = json.dumps(atoms, sort_keys=True, separators=(",", ":"), default=str)
        return sha256((key + payload).encode()).hexdigest()

    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        atoms = obj["atoms"]
        if (obj["key"] != key or not isinstance(atoms, list)
                or len(atoms) != len(turns) or obj["checksum"] != checksum(atoms)
                or any(not isinstance(a, list) or any(not isinstance(x, dict) for x in a) for a in atoms)):
            raise ValueError("invalid extraction cache")
        for group in atoms:
            for atom in group:
                if atom.get("expires_at") is not None:
                    atom["expires_at"] = datetime.fromisoformat(atom["expires_at"])
        model.stats["sidecar_hits"] += 1
        return [(i, when, text, a) for (i, when, text, _), a in zip(turns, atoms)]
    except (OSError, ValueError, KeyError, TypeError):
        pass

    events = extract(turns, model, v1)
    if len(events) != len(turns):
        raise ValueError("extract returned wrong number of events")
    atoms = []
    for expected, event in zip(turns, events):
        i, when, text, a = event
        if (i, when, text) != expected[:3] or not isinstance(a, list):
            raise ValueError("extract returned malformed event")
        atoms.append(a)
    # Discarded passes must be attempted again on replay.
    if model.stats["discarded"]:
        return events
    save(path, {"key": key, "checksum": checksum(atoms), "atoms": atoms})
    return events
