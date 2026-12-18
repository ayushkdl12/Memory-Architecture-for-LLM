"""Experimental replay of already validated, chronologically ordered events."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional


@dataclass(frozen=True)
class Event:
    owner: str
    entity: str
    scope: str
    field: str
    value: str
    source_id: str
    operation: str
    target_id: Optional[str] = None


@dataclass(frozen=True)
class TimedEvent:
    event: Event
    effective_at: datetime
    recorded_at: datetime


def _utc(stamp):
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Timezone required")
    return stamp.astimezone(timezone.utc)


def visible_events(history, owner, *, as_of, known_at):
    """Only replay changes effective by as_of and known by known_at.

    Effective order wins over ingestion order. Exact timestamp ties retain
    input order, so the caller must supply a stable sequence for ties.
    """
    cutoff, knowledge = _utc(as_of), _utc(known_at)
    first_record = {}
    for item in history:
        if item.event.owner != owner:
            continue
        effective, recorded = _utc(item.effective_at), _utc(item.recorded_at)
        if effective > cutoff or recorded > knowledge:
            continue
        identity = (effective, item.event)
        first_record[identity] = min(first_record.get(identity, recorded), recorded)
    visible = [(t, r, e) for (t, e), r in first_record.items()]
    return [row[2] for row in sorted(visible, key=lambda row: row[:2])]


def resolve(events, owner, single_fields):
    """Reduce authorized, validated events in effective order without mutating history."""
    if not owner.strip():
        raise ValueError("Owner required")
    active = {}
    for event in events:
        if event.owner != owner:
            continue
        key = (event.entity, event.scope, event.field)
        if not all(s.strip() for s in (*key, event.value, event.source_id)):
            raise ValueError("Incomplete event")
        op = event.operation
        if op == "NOOP":
            continue
        slot = active.setdefault(key, {})
        value = event.value
        if op == "EXPIRE" and not event.target_id:
            raise ValueError("Expiration requires the original source ID")
        if op in {"WITHDRAW", "NEGATE", "EXPIRE"}:
            if event.target_id is None or slot.get(value) == event.target_id:
                slot.pop(value, None)
            continue
        if event.target_id is not None:
            raise ValueError("Unexpected target")
        single = event.field in single_fields
        if op == "REINFORCE":
            if value not in slot:
                raise ValueError("Cannot reinforce an inactive fact")
            continue
        if op == "UPDATE" and single:
            slot.clear()
        elif op not in {"ADD", "APPEND"} or (
            single and (op == "APPEND" or (slot and value not in slot))
        ):
            raise ValueError("Unresolved change")
        slot.setdefault(value, event.source_id)
    return active
