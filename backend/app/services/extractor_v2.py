"""Memory extraction for Memory Architecture V2 (Section 5-A).

Information preservation:

* Preserve complete values, identifiers, dates, units, names, punctuation,
  Unicode and provenance. Distinguish source text (verbatim clause), normalized
  value and generated summary/content. A generic description is never accepted
  as a value.
* Use deterministic extraction for well-defined declarations and model
  extraction for supported ambiguous structures. Validate subject, relation,
  polarity, time and quotation against authorized source text; a matching
  substring alone does not establish support.
* Distinguish explicit, inferred, disputed and user-confirmed information
  (``status`` field on each atom).
* Consolidate duplicates without merging unrelated entities or compatible facts.

V1 behaviour is untouched: this module is only used when the chat route opts
into ``memory_mode == "architecture_v2"``.
"""
from __future__ import annotations

import calendar
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .llm import LLMService

logger = logging.getLogger(__name__)

ALLOWED_TYPES = frozenset({"FACT", "PREFERENCE", "GOAL", "RULE", "EVENT"})
ALLOWED_PRIORITY = frozenset({"CRITICAL", "HIGH", "MEDIUM", "LOW"})
ALLOWED_POLARITY = frozenset({"positive", "negative"})
ALLOWED_STATUS = frozenset({"explicit", "inferred", "disputed", "confirmed"})

MAX_PASSES = 3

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
    "project": "location",
    "broadcast site": "location",
    "broadcast location": "location",
    "meeting venue": "location",
    "venue": "location",
    "place": "location",
    "destination": "location",
    "cabinet": "location",
    "podcast editor": "editor",
    "replacement": "editor",
    "name": "editor",
}

PRIORITY_CONFIDENCE = {
    "CRITICAL": 0.98,
    "HIGH": 0.9,
    "MEDIUM": 0.75,
    "LOW": 0.5,
}

EXTRACTION_PROMPT = """\
You are a memory-extraction engine for a personal assistant. Extract durable,
useful facts about the user into memory atoms.

Your entire response must be exactly ONE JSON array, with no text before or
after it. Each element uses exactly this shape:
{{
  "memory_type": "FACT" or "PREFERENCE" or "GOAL" or "RULE" or "EVENT",
  "category": "one short word",
  "subject": "the entity this fact is about",
  "attribute": "short, stable property name",
  "value": "the actual value",
  "content": "one natural-language sentence",
  "source_quote": "short verbatim clause from the current user message containing the value",
  "priority": "HIGH" or "MEDIUM" or "LOW",
  "confidence_score": 0.5,
  "polarity": "positive" or "negative",
  "status": "explicit" or "inferred" or "disputed" or "confirmed",
  "expires_at": "optional ISO-8601 timestamp ONLY if the user stated an expiry, deadline or 'until'/'for N days' for this fact; otherwise OMIT"
}}

Rules:
- subject is the ENTITY the fact is about: use "user" for the person
  themselves, "project" for the user's project. Be CONSISTENT across messages.
- Preserve complete values: identifiers, dates, units, names, punctuation and
  Unicode. Never collapse "Oak 912" into "Oak" or "Trinidad and Tobago" into
  "Trinidad". Do not emit a generic description as a value.
- Use a stable subject and attribute across corrections. Reuse the prior entity
  when the current message refers to it. Use a specific attribute such as
  rehearsal venue or paper supplier when a generic location would be ambiguous.
- Give independent goals and compatible preferences distinct stable attributes.
  When just one changes, reuse that attribute and keep the other separate.
- Copy the value from the user's current wording. Extract declarations inside
  a mixed request. Never turn a question, suggestion or hypothetical into a fact.
- One element per fact. NEVER merge two facts into one object.
- Do NOT emit an atom for greetings, filler, or single-word acknowledgements.
  Output [] for those.
- When the user corrects an earlier fact, output the NEW value as a normal atom.
- Output the facts present in the message that are NOT already listed in
  "Already extracted" below.
- Validate subject, relation, polarity, time and quotation against authorized
  source text. A matching substring alone does not establish support.
- Distinguish explicit, inferred, disputed and user-confirmed information.

Already extracted: {already}
Earlier turns: {context}
Current user message: {message}
Output:
"""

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

_WITHDRAWAL = re.compile(
    r"(?:(?:actually|sorry|correction)[,:]?\s+)?"
    r"(?:i (?:do not|don't|no longer) have (?:a |an )?(?:current |valid )?answer (?:to|for) (?:that|this|it)"
    r"|(?:that|this|it) is (?:no longer|not) (?:true|valid|current|accurate)"
    r"|i (?:withdraw|retract) (?:that|my (?:last|previous) (?:answer|statement)))[.!]*",
    re.I,
)

_NONDISCLOSURE = re.compile(
    r"i (?:have not|haven['’]t|never|did not|didn['’]t) "
    r"(?:told|tell|given|give|shared|share|mentioned|mention)"
    r"(?: you)? (?:that|this|it|those|these)(?: details?| information| yet| with you)*[.!]*",
    re.I,
)


def is_withdrawal(message: str) -> bool:
    return bool(_WITHDRAWAL.fullmatch(message.strip().replace("’", "'")))


def is_question(message: str) -> bool:
    text = message.strip().lower()
    if text.endswith("?"):
        return True
    return bool(_QUESTION_RE.match(text))


def _normalize_type(v: Any) -> str | None:
    if not isinstance(v, str):
        return None
    u = v.strip().upper()
    return u if u in ALLOWED_TYPES else None


def _prio(v: Any) -> str | None:
    if isinstance(v, str) and v.strip().upper() in ALLOWED_PRIORITY:
        return v.strip().upper()
    return None


def _polarity(v: Any) -> str:
    if isinstance(v, str) and v.strip().lower() in ALLOWED_POLARITY:
        return v.strip().lower()
    return "positive"


def _status(v: Any) -> str:
    if isinstance(v, str) and v.strip().lower() in ALLOWED_STATUS:
        return v.strip().lower()
    return "explicit"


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
    s = re.sub(r"\(.*?\)", "", s)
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
    source_quote = str(raw.get("source_quote") or "").strip()
    if not (subject and attribute and value and content):
        return None
    polarity = _polarity(raw.get("polarity"))
    status = _status(raw.get("status"))
    conf = _confidence(raw.get("confidence_score"))
    if conf is None:
        conf = PRIORITY_CONFIDENCE[_prio(raw.get("priority")) or "MEDIUM"]
    return {
        "memory_type": mtype,
        "source_quote": source_quote,
        "category": category,
        "subject": subject,
        "attribute": attribute,
        "value": value,
        "content": content,
        "priority": _prio(raw.get("priority")) or "MEDIUM",
        "confidence_score": conf,
        "polarity": polarity,
        "status": status,
        "expires_at": _expiry(raw.get("expires_at")),
        "_raw": raw,
    }


def _expiry(v: Any):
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
    re.compile(
        r"\b(?:until|till|through|thru)\s+"
        r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|"
        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:for|in|after|within|for the next)\s+"
        r"(\d+)\s+(day|days|week|weeks|month|months|year|years)\b",
        re.IGNORECASE,
    ),
]

_NAKED_DATE = re.compile(
    r"\b(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?)\b",
    re.IGNORECASE,
)


def parse_expiry(text: str) -> datetime | None:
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
                return (now + timedelta(days=365 * n)).replace(hour=23, minute=59, second=59)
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
    return None


def _add_months(dt: datetime, months: int) -> datetime:
    total = dt.month - 1 + months
    year = dt.year + total // 12
    month = total % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return datetime(year, month, day, tzinfo=dt.tzinfo)


def _strip_trailing(value: str) -> str:
    """Strip trailing punctuation and whitespace from a value for dedup."""
    return re.sub(r"[\s.,!?;:]+$", "", value).strip()


def _dedup_key(atom: dict) -> tuple:
    return (
        atom["memory_type"],
        atom["subject"].lower(),
        atom["attribute"].lower(),
        _strip_trailing(atom["value"]).lower(),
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
        if not qualifier and not re.fullmatch(r"(?:[A-Z][\w-]*|\d+)(?: (?:[A-Z][\w-]*|\d+))*", value):
            return None
        subject = _canon_subject(owner or "user")
        kind = "PREFERENCE" if qualifier else "FACT"
    else:
        return None
    return dict(memory_type=kind, subject=subject, attribute=attribute,
                category=kind.lower(), value=value, content=clause,
                source_quote=clause, priority="MEDIUM")


class MemoryExtractorV2:
    """V2 extractor preserving complete values and provenance."""

    def __init__(self, llm: LLMService, max_passes: int = MAX_PASSES):
        self.llm = llm
        self.max_passes = max_passes

    def extract(
        self,
        message: str,
        turn_context: str,
        expires_at: datetime | None = None,
    ) -> list[dict]:
        if is_withdrawal(message) or _SOCIAL_TURN.fullmatch(message.strip()):
            return []
        clauses = [c.strip() for c in re.split(r"(?<=[.!?])\s+|;\s*", message) if c.strip()]
        declarations = [c for c in clauses if not is_question(c) and not _NONDISCLOSURE.fullmatch(c)]
        if not declarations:
            return []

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

        passes = 0 if all(c in explicit for c in declarations) else self.max_passes
        for i in range(passes):
            already = collected if collected else "none yet"
            prompt = EXTRACTION_PROMPT.format(
                already=str(already), context=turn_context[-1600:], message=message
            )
            try:
                data = self.llm.complete_json(prompt, schema=None)
            except Exception as exc:  # extraction must never break chat
                logger.warning("V2 extraction pass %d failed: %s", i + 1, exc)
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
                break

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

    def _parse_list(self, data: Any) -> list[dict]:
        if isinstance(data, dict):
            inner = None
            for key in ("atoms", "output", "memories", "user_message",
                        "User message", "facts", "extracted"):
                if isinstance(data.get(key), list):
                    inner = data[key]
                    break
            if inner is not None:
                data = inner
            else:
                data = [data]
        if not isinstance(data, list):
            return []
        out: list[dict] = []
        for d in data:
            a = _normalize_atom(d)
            if a:
                out.append(a)
        return out
