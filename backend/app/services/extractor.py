"""Memory extraction: turn conversation logs into structured memory atoms.

The extraction LLM is prompted to return a JSON array of atoms. Trivial
messages (greetings, filler) must produce NO atoms.

Local 3B models (see note on 8GB laptops) tend to emit a single JSON object
rather than a full array, and may under-report every fact in one pass. So the
extractor:
  1. tolerates `dict` OR `list` (wraps singleton into a list),
  2. runs up to N passes, feeding already-extracted atoms back to the model so
     each pass attempts to recover remaining facts,
  3. deduplicates by (memory_type, subject, attribute, value).
"""
from __future__ import annotations

import calendar
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .llm import LLMService

logger = logging.getLogger(__name__)

ALLOWED_TYPES = {"FACT", "PREFERENCE", "GOAL", "RULE", "EVENT", "COMPOSITE"}
ALLOWED_PRIORITY = {"CRITICAL", "HIGH", "MEDIUM", "LOW"}

# Priority -> default confidence. Used only when the LLM omits or mangles
# confidence_score, so priorities are never all equal.
PRIORITY_CONFIDENCE = {
    "CRITICAL": 0.98,
    "HIGH": 0.9,
    "MEDIUM": 0.75,
    "LOW": 0.5,
}

MAX_PASSES = 3

# Both supported providers accept JSON Schema. Keep optional fields optional
# so a missing deadline does not require the model to invent one.
ATOM_LIST_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            **{key: {"type": "string"} for key in
               ("subject", "attribute", "value", "content", "source_quote", "category", "expires_at")},
            "memory_type": {"type": "string", "enum": sorted(ALLOWED_TYPES)},
            "priority": {"type": "string", "enum": sorted(ALLOWED_PRIORITY)},
            "confidence_score": {"type": "number"},
            "structure": {"type": "object"},  # Optional structured data for COMPOSITE type
            "structure_type": {"type": "string"},  # e.g., "contact", "address", "project"
            "structured_value": {"type": "object"},  # canonical {"type": ..., ...} for COMPOSITE
        },
        "required": ["memory_type", "subject", "attribute", "value", "content", "source_quote"],
    },
}

# ---------------------------------------------------------------------------
# COMPOSITE memory atoms
# ---------------------------------------------------------------------------
# A COMPOSITE atom stores a group of related fields as one structured value
# (e.g. a contact, an address, a project record) instead of a single string.
# The LLM emits a flat-ish object; we normalize it into the canonical
# ``{"type": <structure_type>, ...fields}`` shape and validate it against the
# known template before it is ever stored (models are not trusted).
#
# ``structure_type`` is the discriminator. Templates declare the allowed fields
# and the minimum required ones. Fields typed ``object`` hold NESTED attributes
# (e.g. ``contact.address``), which are preserved as-is.
COMPOSITE_TEMPLATES = {
    "contact": {
        "description": "A person's or company's contact details.",
        "required": ["name"],
        "properties": {
            "name": {"type": "string"},
            "email": {"type": "string", "format": "email"},
            "phone": {"type": "string"},
            "company": {"type": "string"},
            "role": {"type": "string"},
            "address": {"type": "object"},  # nested address block
            "notes": {"type": "string"},
        },
    },
    "address": {
        "description": "A physical mailing address.",
        "required": ["street", "city"],
        "properties": {
            "street": {"type": "string"},
            "city": {"type": "string"},
            "state": {"type": "string"},
            "postal_code": {"type": "string"},
            "country": {"type": "string"},
        },
    },
    "project": {
        "description": "A project record (name, status, deadline, tags).",
        "required": ["name"],
        "properties": {
            "name": {"type": "string"},
            "description": {"type": "string"},
            "status": {
                "type": "string",
                "enum": ["planning", "active", "on_hold", "completed", "cancelled"],
            },
            "deadline": {"type": "string", "format": "date"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "owner": {"type": "object"},  # nested {name, email, role}
        },
    },
    "event": {
        "description": "A scheduled one-time event.",
        "required": ["title", "date"],
        "properties": {
            "title": {"type": "string"},
            "date": {"type": "string", "format": "date-time"},
            "location": {"type": "string"},
            "attendees": {"type": "array", "items": {"type": "string"}},
            "description": {"type": "string"},
        },
    },
}

# JSON Schema for a canonical structured value. Used both as the schema handed
# to the extraction model and as the documented contract for composite atoms.
# ``type`` is the discriminator selecting the template.
def _composite_template_schema() -> dict:
    return {
        "type": "object",
        "required": ["type"],
        "properties": {
            "type": {"type": "string", "enum": sorted(COMPOSITE_TEMPLATES)},
        },
        "additionalProperties": True,
    }


COMPOSITE_SCHEMA = _composite_template_schema()

_SCALAR_TYPES = (str, int, float)


def _coerce_scalar(v: Any):
    """Coerce a scalar leaf to a trimmed string; keep containers untouched."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return ""
    if isinstance(v, _SCALAR_TYPES):
        return str(v).strip()
    return v


def _normalize_structure_fields(fields: dict, props: dict) -> dict:
    """Keep only declared fields, coerce scalars, preserve nested containers.

    With empty ``props`` (free-form nested objects such as ``contact.address``)
    every key is kept; with a template's properties, undeclared fields (and the
    ``type`` discriminator) are dropped.
    """
    out: dict = {}
    for key, val in fields.items():
        if props and key not in props:
            continue  # drop undeclared fields (and the `type` discriminator)
        prop = props.get(key) or {}
        ptype = prop.get("type", "string")
        if ptype == "object" and isinstance(val, dict):
            out[key] = _normalize_structure_fields(val, {})  # nested: keep all keys
        elif ptype == "array" and isinstance(val, list):
            out[key] = [x for x in (_coerce_scalar(v) for v in val) if x]
        elif isinstance(val, dict):
            out[key] = val  # unknown nested container preserved verbatim
        elif isinstance(val, list):
            out[key] = [x for x in (_coerce_scalar(v) for v in val) if x]
        else:
            v = _coerce_scalar(val)
            if v:
                out[key] = v
    return out


def normalize_composite(
    structure: Any, structure_type: Any = None
) -> dict | None:
    """Validate + normalize a composite structure against its template.

    Accepts either ``{"type": "contact", ...fields}`` or a bare fields dict
    paired with a ``structure_type``. Returns the canonical
    ``{"type": <structure_type>, ...normalized fields}`` dict, or ``None`` if
    the discriminator is unknown or a required field is missing/empty.
    """
    if not isinstance(structure, dict) or not structure:
        return None
    stype = structure_type
    if not isinstance(stype, str) or not stype.strip():
        stype = structure.get("type")
    if not isinstance(stype, str):
        return None
    stype = stype.strip().lower()
    if stype not in COMPOSITE_TEMPLATES:
        return None
    tpl = COMPOSITE_TEMPLATES[stype]
    fields = _normalize_structure_fields(structure, tpl["properties"])
    for req in tpl.get("required", ()):
        if not fields.get(req):
            return None
    canonical = {"type": stype}
    canonical.update(fields)
    return canonical


def _composite_summary(structure: dict) -> str:
    """Short human summary of a composite (used as the flat `value`)."""
    stype = structure.get("type") or "composite"
    parts = [
        str(v) for k, v in structure.items()
        if k != "type" and isinstance(v, _SCALAR_TYPES) and str(v).strip()
    ]
    return (stype + ": " + ", ".join(parts[:3])) if parts else stype

# Canonicalize attribute synonyms so the same fact always maps to the same
# (subject, attribute) key — required for reliable temporal versioning.
ATTRIBUTE_SYNONYMS = {
    "project deadline": "deadline",
    "project_deadline": "deadline",
    "due date": "deadline",
    "due_date": "deadline",
    "deadline date": "deadline",
    "deadline_date": "deadline",
    "preferred theme": "theme",
    "preferred_theme": "theme",
    "preferred language": "language",
    "preferred_language": "language",
    "programming language": "language",
    "programming_language": "language",
    "coding language": "language",
    "coding_language": "language",
    "favorite food": "food",
    "preferred food": "food",
    "preferred_food": "food",
    "preferred name": "name",
    "preferred_name": "name",
    "email address": "email",
    "email_address": "email",
    "phone number": "phone",
    "phone_number": "phone",
    "choir rehearsal venue": "rehearsal venue",
    "rehearsal location": "rehearsal venue",
    "rehearsal space": "rehearsal venue",
    "paper stock supplier": "paper supplier",
    "home town": "location",
    "home_town": "location",
    "job title": "role",
    "job_title": "role",
    "company name": "company",
    "company_name": "company",
    "work location": "workplace",
    "work_location": "workplace",
    "programming skill": "skill",
    "birthday": "event",
}

EXTRACTION_PROMPT = """\
You are a memory-extraction engine for a personal assistant. Extract durable,
useful facts about the user into memory atoms.

Your entire response must be exactly ONE JSON array, with no text before or
after it. Each element uses exactly this shape:
{{
  "memory_type": "FACT" or "PREFERENCE" or "GOAL" or "RULE" or "EVENT" or "COMPOSITE",
  "category": "one short word",
  "subject": "the entity this fact is about",
  "attribute": "short, stable property name",
  "value": "the actual value (for COMPOSITE: a brief summary)",
  "content": "one natural-language sentence",
  "source_quote": "short verbatim clause from the current user message containing the value",
  "priority": "HIGH" or "MEDIUM" or "LOW",
  "confidence_score": 0.5,
  "expires_at": "optional ISO-8601 timestamp (e.g. 2026-06-30T23:59:59) ONLY if the user stated an expiry, deadline or 'until'/'for N days' for this fact; otherwise OMIT",
  "structure": "OPTIONAL: for COMPOSITE type only - structured object with typed fields",
  "structure_type": "OPTIONAL: for COMPOSITE type only - one of: contact, address, project, event"
}}

Rules:
- subject is the ENTITY the fact is about: use "user" for the person
  themselves, "project" for the user's project. Be CONSISTENT across messages.
- Use a stable subject and attribute across corrections. Reuse the prior entity
  when the current message refers to it. Use a specific attribute such as
  rehearsal venue or paper supplier when a generic location would be ambiguous.
- Give independent goals and compatible preferences distinct stable attributes.
  For example, use running distance and reading target for separate goals,
  or editor theme and terminal theme for preferences. When just one changes,
  reuse that attribute and keep the other one separate.
- Copy the value from the user's current wording. Extract declarations inside
  a mixed request. Never turn a question, suggestion or hypothetical into a fact.
- Earlier turns below are for resolving references only. Every new value must
  be supported by the current message.
- memory_type: FACT=stable fact, PREFERENCE=a user preference, GOAL=an
  objective, RULE=a hard constraint, EVENT=a specific one-time event.
  COMPOSITE=structured multi-field data (contact, address, project, event).
- For COMPOSITE type: include "structure" object with the structured fields
  and "structure_type" indicating the template. The "value" should be a
  brief summary (e.g., "John Doe - john@example.com").
- One element per fact. NEVER merge two facts into one object (except COMPOSITE
  which groups related fields by design).
- Do NOT emit an atom for greetings, filler, or single-word acknowledgements.
  Output [] for those.
- When the user corrects an earlier fact, output the NEW value as a normal atom.
- Output the facts present in the message that are NOT already listed in
  "Already extracted" below.

Already extracted: {already}
Earlier turns: {context}
Current user message: {message}
Output:
"""


def _normalize_type(v: Any) -> str | None:
    if not isinstance(v, str):
        return None
    u = v.strip().upper()
    if u in ALLOWED_TYPES:
        return u
    return None


def _prio(v: Any) -> str | None:
    if isinstance(v, str) and v.strip().upper() in ALLOWED_PRIORITY:
        return v.strip().upper()
    return None


def _confidence(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(1.0, f))


def _canon_subject(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _canon_attribute(s: str) -> str:
    s = s.replace("_", " ")
    s = re.sub(r"\(.*?\)", "", s)  # drop parentheticals
    s = s.strip().lower()
    s = re.sub(r"\s+", " ", s)
    s = s.removeprefix("preferred ")
    s = ATTRIBUTE_SYNONYMS.get(s, s)
    return s


def _normalize_atom(raw: Any) -> dict | None:
    if not isinstance(raw, dict):
        return None
    mtype = _normalize_type(raw.get("memory_type"))
    if mtype is None:
        return None
    category = str(raw.get("category") or "").strip() or "general"
    subject = _canon_subject(str(raw.get("subject") or ""))
    attribute = _canon_attribute(str(raw.get("attribute") or ""))
    value = str(raw.get("value") or "").strip()
    content = str(raw.get("content") or "").strip()
    if not (subject and attribute and value and content):
        return None

    # COMPOSITE: validate + normalize the structure against its template.
    # Models are not trusted, so an unknown discriminator or a missing
    # required field drops the atom instead of storing junk.
    composite = None
    if mtype == "COMPOSITE":
        composite = normalize_composite(
            raw.get("structure") or raw.get("structured_value"),
            raw.get("structure_type"),
        )
        if composite is None:
            return None

    atom = {
        "memory_type": mtype,
        "source_quote": str(raw.get("source_quote") or "").strip(),
        "category": category,
        "subject": subject,
        "attribute": attribute,
        "value": value,
        "content": content,
        "priority": _prio(raw.get("priority")) or "MEDIUM",
        # LLM-supplied confidence is honored when present and within [0,1];
        # otherwise derive it from priority so HIGH/MEDIUM/LOW tiers differ
        # instead of all defaulting to the same value.
        "confidence_score": (
            _confidence(raw.get("confidence_score"))
            if _confidence(raw.get("confidence_score")) is not None
            else PRIORITY_CONFIDENCE[_prio(raw.get("priority")) or "MEDIUM"]
        ),
        "expires_at": _expiry(raw.get("expires_at")),
    }

    if mtype == "COMPOSITE":
        # Store the canonical {"type": ..., ...fields} form, never the raw
        # model output, so consumers can trust structure_type to match.
        atom["structure"] = composite
        atom["structure_type"] = composite["type"]

    return atom


def _expiry(v: Any):
    """Accept an ISO-8601/date string for expires_at; return a tz-aware UTC
    datetime (end-of-day for bare dates) or None."""
    if not isinstance(v, str):
        return None
    try:
        dt = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


_MONTH_NAMES = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {
    m.lower(): i for i, m in enumerate(calendar.month_abbr) if m
}

_MEMORY_VERB = re.compile(
    r"\b(remember|keep|store|save|note|memorize|recall|don'?t forget)\b",
    re.IGNORECASE,
)

_EXPIRY_PATTERNS = [
    # "until 2026-06-30" / "till June 30, 2026" / "through 2026-06-30"
    re.compile(
        r"\b(?:until|till|through|thru)\s+"
        r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|"
        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})",
        re.IGNORECASE,
    ),
    # "remember X for 2 weeks" / "keep this for 3 days"
    re.compile(
        r"\b(?:for|in|after|within|for the next)\s+"
        r"(\d+)\s+(day|days|week|weeks|month|months|year|years)\b",
        re.IGNORECASE,
    ),
]

_NAKED_DATE = re.compile(
    r"\b(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?)\b",
    re.IGNORECASE,
)


def parse_expiry(text: str) -> datetime | None:
    """Deterministic fallback: pull an expiry out of plain language.

    - "until/till/through <date>" is unambiguous and always honored.
    - Relative ("for N days") and bare dates are only honored when the user
      phrased it as a memory request (remember/keep/store/note…).
    Returns a tz-aware UTC datetime or None.
    """
    now = datetime.now(timezone.utc)
    low = text.lower()

    for m in _EXPIRY_PATTERNS[0].finditer(low):
        dt = _parse_date_token(m.group(1))
        if dt:
            return dt

    if _MEMORY_VERB.search(low):
        for m in _EXPIRY_PATTERNS[1].finditer(low):
            n = int(m.group(1))
            unit = m.group(2)
            if unit.startswith("day"):
                return (now + timedelta(days=n)).replace(hour=23, minute=59, second=59)
            if unit.startswith("week"):
                return (now + timedelta(weeks=n)).replace(hour=23, minute=59, second=59)
            if unit.startswith("month"):
                return _add_months(now, n).replace(hour=23, minute=59, second=59)
            if unit.startswith("year"):
                return (now + timedelta(days=365 * n)).replace(
                    hour=23, minute=59, second=59
                )

        m = _NAKED_DATE.search(low)
        if m:
            dt = _parse_date_token(m.group(1))
            if dt and dt > now:
                return dt

    return None


def _parse_date_token(token: str) -> datetime | None:
    now = datetime.now(timezone.utc)
    token = token.strip()
    for src_fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(token, src_fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    m = re.match(
        r"(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?)\s+"
        r"(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?",
        token,
        re.IGNORECASE,
    )
    if m:
        month = _MONTH_NAMES[m.group(1).lower()]
        day = int(m.group(2))
        year = int(m.group(3)) if m.group(3) else now.year
        try:
            return datetime(year, month, day, 23, 59, 59, tzinfo=timezone.utc)
        except ValueError:
            return None

    # bare "2026-06-30" handled above; bare numeric month/day handled by
    # month-name parse; anything else is unsupported.
    return None


def _add_months(dt: datetime, months: int) -> datetime:
    total = dt.month - 1 + months
    year = dt.year + total // 12
    month = total % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return datetime(year, month, day, tzinfo=dt.tzinfo)


def _dedup_key(atom: dict) -> tuple:
    return (
        atom["memory_type"],
        atom["subject"].lower(),
        atom["attribute"].lower(),
        atom["value"].lower(),
    )


# Match a complete social turn only. A greeting followed by a declaration
# must still reach the extractor.
_SOCIAL_TURN = re.compile(
    r"(?:hi|hello|hey|hiya|howdy|good (?:morning|evening|afternoon|night)|"
    r"bye|goodbye|see you|take care|thanks(?: a lot)?|thank you|many thanks|cheers|"
    r"ok(?:ay)?(?: then)?|alright|sure|yep|yeah|yes|no|nope|nah|fine|great|cool|"
    r"nice|awesome|perfect|got it|understood|sounds good|all right|right|indeed|"
    r"h+m+|uh|um|oh|aha|wow|lol|haha)[.!?]*", re.I
)

_QUESTION_RE = re.compile(
    r"^(what|when|where|which|who|whose|whom|how|why|do|does|did|is|are|was|"
    r"were|can|could|will|would|should|shall|may|might|have|has|had|"
    r"tell me|show me|remind me)\b",
    re.IGNORECASE,
)


def is_question(message: str) -> bool:
    """A cheap, deterministic guard: questions never create memory atoms."""
    text = message.strip().lower()
    if text.endswith("?"):
        return True
    return bool(_QUESTION_RE.match(text))


# A standalone withdrawal is a state change, never a new positive fact.
_WITHDRAWAL = re.compile(
    r"(?:(?:actually|sorry|correction)[,:]?\s+)?"
    r"(?:i (?:do not|don't|no longer) have (?:a |an )?(?:current |valid )?answer (?:to|for) (?:that|this|it)"
    r"|(?:that|this|it) is (?:no longer|not) (?:true|valid|current|accurate)"
    r"|i (?:withdraw|retract) (?:that|my (?:last|previous) (?:answer|statement)))[.!]*",
    re.I,
)


def is_withdrawal(message: str) -> bool:
    return bool(_WITHDRAWAL.fullmatch(message.strip().replace("’", "'")))


_NONDISCLOSURE = re.compile(
    r"i (?:have not|haven['’]t|never|did not|didn['’]t) "
    r"(?:told|tell|given|give|shared|share|mentioned|mention)"
    r"(?: you)? (?:that|this|it|those|these)(?: details?| information| yet| with you)*[.!]*",
    re.I,
)


def _explicit_slot(clause: str) -> dict | None:
    """Ground a single personal declaration, keeping owner and full value together."""
    text = clause.strip().rstrip(".!")
    if re.search(r"\b(and|but|if|unless|because|or|not|never|no|either|probably|maybe|"
                 r"until|when|perhaps|might|possibly|sometimes|usually|currently unknown)\b|[,;]", text, re.I):
        return None
    goal = re.fullmatch(r"my ([\w -]+?) (goal|target) is (?:now )?(.+)", text, re.I)
    preference = re.fullmatch(r"i (?:now )?prefer (.+?) for my ([\w -]+)", text, re.I)
    named = re.fullmatch(
        r"my (?:([\w -]+?)['’]s )?(preferred |favou?rite )?([\w -]+?) is "
        r"(?:now )?(?:called |named )?([\w][\w -]*)", text, re.I
    )
    subject = "user"
    if goal:
        name, label, value = goal.groups()
        kind, attribute = "GOAL", name + " " + label
    elif preference:
        value, attribute = preference.groups()
        kind = "PREFERENCE"
    elif named:
        owner, qualifier, attribute, value = named.groups()
        # Leave free-form predicates ("my friend is moving abroad") to the model.
        if not qualifier and not re.fullmatch(r"(?:[A-Z][\w-]*|\d+)(?: (?:[A-Z][\w-]*|\d+))*", value):
            return None
        subject = _canon_subject(owner or "user")
        kind = "PREFERENCE" if qualifier else "FACT"
    else:
        return None
    return _normalize_atom(dict(memory_type=kind, subject=subject, attribute=attribute,
                                category=kind.lower(), value=value, content=clause,
                                source_quote=clause, priority="MEDIUM"))


class MemoryExtractor:
    def __init__(self, llm: LLMService, max_passes: int = MAX_PASSES):
        self.llm = llm
        self.max_passes = max_passes

    def _parse_list(self, data: Any) -> list[dict]:
        """Normalize the model output into a clean list of atoms."""
        if isinstance(data, dict):
            # tolerate {"atoms": [...]} and common model variants
            inner = None
            for key in ("atoms", "output", "memories", "user_message",
                        "User message", "facts", "extracted"):
                if isinstance(data.get(key), list):
                    inner = data[key]
                    break
            if inner is not None:
                data = inner
            else:
                data = [data]  # singleton object -> wrap
        if not isinstance(data, list):
            return []
        out: list[dict] = []
        for d in data:
            a = _normalize_atom(d)
            if a:
                out.append(a)
        return out

    def extract(
        self,
        message: str,
        turn_context: str,
        expires_at: datetime | None = None,
    ) -> list[dict]:
        if is_withdrawal(message) or _SOCIAL_TURN.fullmatch(message.strip()):
            return []
        # Split independent possessive declarations without breaking values
        # containing conjunctions, such as "Trinidad and Tobago".
        clauses = [c.strip() for c in re.split(r"(?<=[.!?])\s+|;\s*", message) if c.strip()]
        declarations = [c for c in clauses if not is_question(c) and not _NONDISCLOSURE.fullmatch(c)]
        if not declarations:
            return []

        # A correction preamble carries no value of its own.
        declarations = [re.sub(r"^(?:this|that) has changed:\s*", "", c, flags=re.I)
                        for c in declarations]
        parts = []
        for clause in declarations:
            if re.search(r"\b(if|unless|would|might)\b", clause, re.I):
                parts.append(clause)
            else:
                parts.extend(re.split(r",?\s+and\s+(?:also\s+)?(?=my\s+)", clause, flags=re.I))
        declarations = [part for part in parts
                        if not re.fullmatch(r"I (?:still )?prefer (?:that|this|it)[.!]*", part, re.I)]
        explicit = {c: atom for c in declarations if (atom := _explicit_slot(c))}
        collected = list(explicit.values())
        seen_keys = {_dedup_key(atom) for atom in collected}

        # Fully parsed declarations already exclude all model proposals below.
        # Avoid an expensive call when there is no remaining text to extract.
        passes = 0 if all(c in explicit for c in declarations) else self.max_passes
        for i in range(passes):
            already = collected if collected else "none yet"
            prompt = EXTRACTION_PROMPT.format(
                already=str(already), context=turn_context[-1600:], message=message
            )
            try:
                data = self.llm.complete_json(prompt, schema=ATOM_LIST_SCHEMA)
            except Exception as exc:  # extraction must never break chat
                logger.warning("Extraction pass %d failed: %s", i + 1, exc)
                break

            new_atoms = self._parse_list(data)
            added = False
            for a in new_atoms:
                if a["value"] in {"that", "this", "it", "those", "these"}:
                    continue
                value_pattern = r"(?<!\w)" + re.escape(a["value"]) + r"(?!\w)"
                quote = a["source_quote"]
                if not (quote and any(quote in c for c in declarations)
                        and re.search(value_pattern, quote, re.IGNORECASE)):
                    quote = next((c for c in declarations if re.search(value_pattern, c, re.IGNORECASE)), "")
                if not quote:
                    continue
                if any(quote in clause for clause in explicit):
                    continue
                a["source_quote"] = quote
                if not re.search(value_pattern, a["content"], re.IGNORECASE):
                    a["content"] = quote
                key = _dedup_key(a)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                collected.append(a)
                added = True

            if not added:
                break  # no new facts recovered -> stop

        # --- expiry precedence -------------------------------------------------
        # 1. explicit expiry from the request (calendar picker) wins,
        # 2. else the LLM's own expires_at, 3. else deterministic text parse.
        if not collected:
            return collected
        if expires_at is not None:
            for a in collected:
                a["expires_at"] = expires_at
        else:
            parsed = parse_expiry(message)
            for a in collected:
                if a.get("expires_at") is None and parsed is not None:
                    a["expires_at"] = parsed

        return collected
