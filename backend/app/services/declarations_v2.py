"""Conservative deterministic path for explicit, current user declarations.

Callers supply trusted message metadata, never identity fields from generated text.
Unresolved turns require separate validation before they can affect replay.
"""
from dataclasses import dataclass
from datetime import datetime
import re

from .grounding_v2 import validate, valid_value
from .temporal_v2 import Event, TimedEvent, _utc

FIELDS = {"preferred editor": "editor", "primary editor": "editor",
          "employer": "employer", "hometown": "hometown",
          "favorite game": "favorite_game", "project": "project"}
SINGLE = frozenset(FIELDS.values())
_DECLARATION = re.compile(
    r"(?P<change>actually,\s*|this has changed:\s*)?"
    r"my (?:(?P<person>colleague|sister|brother|mother|father|partner)['’]s )?"
    r"(?P<field>" + "|".join(FIELDS) + r") is "
    r"(?P<modifier>now |no longer |not )?(?:called )?(?P<value>.+)", re.I)


@dataclass(frozen=True)
class Turn:
    owner: str
    source_id: str
    role: str
    text: str
    recorded_at: datetime


def extract(turns, owner, *, propose=None):
    """Return timestamped events and unresolved authorized user message IDs."""
    if not owner.strip():
        raise ValueError("Owner required")
    events, unresolved, seen = [], [], {}
    for turn in turns:
        if turn.owner != owner or turn.role != "user":
            continue
        _utc(turn.recorded_at)
        if not turn.source_id.strip():
            raise ValueError("Missing source")
        if turn.source_id in seen:
            if seen[turn.source_id] != turn:
                raise ValueError("Conflicting source identity")
            continue
        seen[turn.source_id] = turn
        match = _DECLARATION.fullmatch(turn.text.strip().removesuffix("."))
        if not match:
            if propose is not None:
                event = validate(turn, propose(turn.text))
                if event is not None:
                    events.append(TimedEvent(event, turn.recorded_at, turn.recorded_at))
                    continue
            unresolved.append(turn.source_id)
            continue
        value = match["value"].strip()
        if not valid_value(value):
            unresolved.append(turn.source_id)
            continue
        modifier = (match["modifier"] or "").lower().strip()
        if modifier in {"not", "no longer"}:
            operation = "NEGATE"
        elif match["change"] or modifier == "now":
            operation = "UPDATE"
        else:
            operation = "ADD"
        event = Event(owner, (match["person"] or "self").lower(), "profile",
                      FIELDS[match["field"].lower()], value, turn.source_id, operation)
        events.append(TimedEvent(event, turn.recorded_at, turn.recorded_at))
    return events, unresolved
