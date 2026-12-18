"""V2 evidence serialization for authorized events."""
import json

from backend.app.services.temporal_v2 import Event, resolve, visible_events


def pack_at(history, owner, single_fields, *, as_of, known_at, budget=768):
    events = visible_events(history, owner, as_of=as_of, known_at=known_at)
    return pack(events, owner, single_fields, budget)


def pack(events, owner, single_fields, budget=768):
    active = resolve(events, owner, single_fields)
    lines, omitted = [], []
    for key, slot in active.items():
        for value, source in slot.items():
            line = json.dumps([*key, value, source], ensure_ascii=False)
            if len("\n".join(lines + [line]).encode("utf8")) <= budget:
                lines.append(line)
            else:
                omitted.append(source)
    return "\n".join(lines), omitted
