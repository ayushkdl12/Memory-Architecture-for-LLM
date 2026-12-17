"""Conservative support checks for optional local model proposals."""
import re

from .temporal_v2 import Event

_UNSAFE = re.compile(
    r"\b(?:not|never|no|none|unknown|unsure|undecided|maybe|possibly|probably|"
    r"and|or|but|if|unless|because|might|could|would|will|until|from|starting|"
    r"since|tomorrow|next|formerly|previously|temporarily|soon|after|before|"
    r"was|is|actually|now|effective|instead|yet|anymore)\b", re.I)


def valid_value(value):
    return bool(value and not _UNSAFE.search(value)
                and re.fullmatch(r"[\w][\w .+#&/'’\-]*", value)
                and not value.endswith(".") and not re.search(r"\.\s", value))


# Validate the entire assertion, including its polarity, independently of the model.
FORMS = (
    ("employer", "ADD", r"I work for "),
    ("employer", "UPDATE", r"I now work for "),
    ("employer", "NEGATE", r"I no longer work for "),
    ("editor", "UPDATE", r"I switched my primary editor to "),
    ("preference", "APPEND", r"I (?:also )?like "),
    ("preference", "WITHDRAW", r"I no longer like "),
    ("goal", "APPEND", r"My (?:other )?goal is to "),
    ("goal", "WITHDRAW", r"I no longer plan to "),
)


def validate(turn, proposal):
    if turn.role != "user" or not isinstance(proposal, dict):
        return None
    if set(proposal) != {"field", "operation", "value", "quote"}:
        return None
    if any(not isinstance(v, str) for v in proposal.values()):
        return None
    if proposal["quote"] != turn.text or not valid_value(proposal["value"]):
        return None
    for field, operation, prefix in FORMS:
        if (field, operation) != (proposal["field"], proposal["operation"]):
            continue
        match = re.fullmatch(prefix + r"(.+)", turn.text.strip().removesuffix("."), re.I)
        if match and match[1] == proposal["value"]:
            return Event(turn.owner, "self", "profile", field, match[1], turn.source_id, operation)
    return None
