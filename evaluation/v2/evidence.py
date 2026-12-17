"""Experimental replay of already validated, chronologically ordered events."""
from dataclasses import dataclass
import json


@dataclass(frozen=True)
class Event:
    owner: str
    entity: str
    scope: str
    field: str
    value: str
    source_id: str
    operation: str


def pack(events, owner, single_fields, budget=768):
    """Replay explicit changes only. Return complete evidence and omitted IDs."""
    active = {}
    for event in events:
        if event.owner != owner:
            continue
        if not all(s.strip() for s in vars(event).values()):
            raise ValueError("Incomplete event")
        key = (event.entity, event.scope, event.field)
        slot = active.setdefault(key, {})
        if event.operation in ("WITHDRAW", "NEGATE"):
            slot.pop(event.value, None)
            continue
        if event.operation == "UPDATE" and event.field in single_fields:
            slot.clear()
        elif event.operation != "ADD" or (
            event.field in single_fields and slot and event.value not in slot
        ):
            raise ValueError("Unresolved change")
        slot[event.value] = event.source_id
    lines, omitted = [], []
    for key, slot in active.items():
        for value, source in slot.items():
            line = json.dumps([*key, value, source], ensure_ascii=False)
            if len("\n".join(lines + [line]).encode("utf8")) <= budget:
                lines.append(line)
            else:
                omitted.append(source)
    return "\n".join(lines), omitted
