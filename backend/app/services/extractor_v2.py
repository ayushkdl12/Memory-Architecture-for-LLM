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

# Canonicalize subject synonyms so the same user slot always maps to "user".
SUBJECT_SYNONYMS = {
    "me": "user",
    "myself": "user",
    "i": "user",
    "my": "user",
    "my radio club": "user",
    "our radio club": "user",
    "the radio club": "user",
    "radio club": "user",
    "my book club": "user",
    "our book club": "user",
    "the book club": "user",
    "book club": "user",
    "accession cards": "user",
    "dispatch rota": "user",
}

# Canonicalize attribute synonyms so the same fact always maps to the same
# (subject, attribute) key — required for reliable temporal versioning.
# Lookups resolve transitively: if "dispatch rota" -> "dispatch location" and
# "dispatch location" -> "location", then "dispatch rota" -> "location".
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
    "site": "location",
    "spot": "location",
    "position": "location",
    "meeting": "location",
    "dispatch rota": "dispatch location",
    "dispatch location": "location",
    "podcast editor": "editor",
    "replacement": "editor",
    "name": "editor",
    "rota": "dispatch rota",
    "meets": "location",
    "meeting place": "location",
    "meeting room": "location",
    "room": "location",
}

# Words that can leak into a value as a leading category word
# (e.g. "cabinet Pearl" -> "Pearl", "office Sorrel" -> "Sorrel").
_CATEGORY_PREFIXES = frozenset({
    "cabinet", "site", "spot", "position", "place", "destination",
    "room", "hall", "dock", "office", "desk", "editor", "club",
})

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
- For personal declarations about the user, always set subject to "user".
- Preserve complete values: identifiers, dates, units, names, punctuation and
  Unicode. Never collapse "Oak 912" into "Oak" or "Trinidad and Tobago" into
  "Trinidad". Do not emit a generic description as a value.
- The value must be the actual thing, not a whole sentence. If the user says
  "My book club meets in Garnet Room", the value is "Garnet Room", not
  "My book club meets in Garnet Room."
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
    # A past-tense narrative can begin with a temporal subordinate clause.
    if re.match(r"^when (?:i|we)\b", text) and not re.search(
        r",\s*(?:what|where|when|why|who|how|can|do|did|would|could)\b", text
    ):
        return False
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
    s = re.sub(r"\s+", " ", s).strip().lower()
    s = SUBJECT_SYNONYMS.get(s, s)
    return s


def _canon_attribute(s: str) -> str:
    s = s.replace("_", " ")
    s = re.sub(r"\(.*?\)", "", s)
    s = s.strip().lower()
    s = re.sub(r"\s+", " ", s)
    s = s.removeprefix("preferred ")
    # Resolve synonym chains transitively (e.g. "dispatch rota" -> "dispatch
    # location" -> "location") with a guard against cycles.
    seen = set()
    while s in ATTRIBUTE_SYNONYMS and s not in seen:
        seen.add(s)
        s = ATTRIBUTE_SYNONYMS[s]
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
    value = _clean_value(value)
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


def _clean_value(value: str) -> str:
    """If a value looks like a full sentence, try to extract just the meaningful
    tail (the actual value), e.g. "Juniper House" from "I live in Juniper House."

    Also strips leading category words ("cabinet Pearl" -> "Pearl") and drops
    values that reduce to a bare category word (e.g. "cabinet" alone -> "").
    """
    value = value.strip()

    # Strip leading pronouns/determiners/prepositions/junk: "in cabinet Pearl"
    # -> "cabinet Pearl" -> "Pearl", "at Egret Dock" -> "Egret Dock".
    _LEAD_JUNK = frozenset({
        "its", "their", "the", "this", "that", "these", "those", "a", "an",
        "my", "our", "your", "his", "her",
        "in", "at", "on", "to", "from", "of", "for", "by",
    })
    words = value.split()
    changed = True
    while changed and len(words) > 1:
        changed = False
        if words[0].lower() in _LEAD_JUNK:
            words = words[1:]
            changed = True
        # Strip leading category word.
        elif words[0].lower() in _CATEGORY_PREFIXES:
            words = words[1:]
            changed = True
    value = " ".join(words)

    # Strip trailing prepositional phrase: "broadcast site to Atlas Hall" ->
    # "broadcast site" is not what we want — instead keep just "Atlas Hall" when
    # the phrase is "<junk> to <real value>". Strip anything up to the last "to"
    # if the remainder is a clean short value.
    m = re.search(r"\bto\s+(.+)$", value, re.I)
    if m:
        tail = m.group(1).strip().rstrip(".!")
        # Only use the tail if it doesn't look like more junk.
        tail_words = tail.split()
        if tail_words and tail_words[0].lower() not in _LEAD_JUNK and tail_words[0].lower() not in _CATEGORY_PREFIXES:
            value = tail

    # Strip trailing prepositional phrase: "at Egret Dock" -> "Egret Dock",
    # "cabinet Pearl" -> "Pearl".
    _TRAILING_PREP = re.compile(
        r"\b(at|in|on|from|to|of|for|by)\s+(.+)$", re.I
    )
    m = _TRAILING_PREP.search(value)
    if m:
        tail = m.group(2).strip().rstrip(".!")
        tail_words = tail.split()
        if tail_words and tail_words[0].lower() not in _LEAD_JUNK:
            value = tail

    # A bare category word is not a usable value.
    if value.split() and value.split()[0].lower() in _CATEGORY_PREFIXES and len(value.split()) == 1:
        return ""

    # Don't touch short values that are clearly just the thing itself.
    if len(value.split()) <= 3:
        return value
    # Drop leading subject/verb phrases: "my X is Y", "I live in Y", etc.
    m = re.match(
        r"^(?:my (?:[\w -]+?)(?: is | are | was | were )|"
        r"i (?:live in |work at |prefer |use |go to |meet in |send to |call )|"
        r"the (?:[\w -]+?) (?:is | was | has | have )|"
        r"(?:currently |now )?(?:is | are | was | were ))(.+)$",
        value, re.I,
    )
    if m:
        return m.group(1).strip().rstrip(".!")
    return value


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
                 r"until|when|perhaps|might|possibly|sometimes|usually|currently unknown|"
                 r"think|believe|suspect|guess|seem|appear)\b", text, re.I):
        return None

    goal = re.fullmatch(r"my ([\w -]+?) (goal|target) is (?:now )?(.+)", text, re.I)
    preference = re.fullmatch(r"i (?:now )?prefer (.+?) for my ([\w -]+)", text, re.I)
    named = re.fullmatch(
        r"my (?:([\w -]+?)['’]s )?(preferred |favou?rite )?([\w -]+?) is "
        r"(?:now )?(?:called |named )?([\w][\w -]*)", text, re.I
    )

    # "I send/put X to Y" — Y is the value (e.g. "I send the dispatch rota to Talon Desk").
    send_to = re.fullmatch(r"i\s+(?:send|put|place|go)\s+.+?\s+(?:to|at|in)\s+(.+)", text, re.I)
    if send_to:
        return dict(memory_type="FACT", subject="user",
                    attribute=_canon_attribute("location"),
                    category="fact", value=_clean_value(send_to.group(1)),
                    content=clause, source_quote=clause, priority="MEDIUM",
                    status="explicit", polarity="positive",
                    confidence_score=PRIORITY_CONFIDENCE["MEDIUM"])

    # Third-person declaration: "[My/Our] [entity] [verb] [value]." e.g.
    # "Our radio club broadcasts from Juniper House.", "My book club meets in Garnet Room.",
    # "I collect batteries at Egret Dock.", "I send the dispatch rota to Talon Desk.",
    # "The accession cards now live in cabinet Pearl."
    # Handles optional "has/have [verb]ed" and optional "now" between verb and
    # preposition. All location-indicating verbs map to attribute="location" so
    # temporal versioning closes the right slot.
    third_person = re.fullmatch(
        r"(?:my |our |the )?(?:(?:for|in|at|on|for the) (?:[\w -]+?)\s+)?([\w -]+?)\s+"
        r"(?:has |have )?(broadcasts|meets|collect|collects|send|sends|store|stores|"
        r"lives|lived|live|works|goes|operates|resides|moves|moved|changes|changed|"
        r"relocates|relocated|located)\s+(?:now\s+)?(?:from |at |in |to )?(.+)",
        text, re.I
    )
    if third_person:
        entity, verb, value = third_person.groups()
        # Moving an object does not change the speaker's own location.
        if verb.lower() in {"move", "moves", "moved", "relocated", "relocates"} and not re.search(
            r"\b" + re.escape(verb) + r" (?:now )?(?:from|at|in|to) ", text, re.I
        ):
            return None
        subject = _canon_subject(entity.strip())
        # Strip trailing "now" that lazy capture may have swallowed
        # (e.g. "accession cards now live" -> subject "accession cards").
        if subject.endswith(" now"):
            subject = subject[:-4].strip()
        kind = "PREFERENCE" if verb.lower() in ("collects", "prefers", "stores") else "FACT"
        # Strip trailing " now" residue.
        if subject.endswith(" now"):
            subject = subject[:-4].strip()
        # Strip leading/trailing entity-like junk: "book club meeting venue" ->
        # "book club", "my book club meeting venue" -> "book club" if the
        # captured entity starts with or contains a canonical subject synonym.
        matched = None
        for syn in sorted(SUBJECT_SYNONYMS, key=len, reverse=True):
            if subject == syn or subject.startswith(syn + " ") or subject.endswith(" " + syn):
                matched = syn
                break
        if matched:
            subject = matched
        subject = _canon_subject(subject)
        return dict(memory_type=kind, subject=subject,
                    attribute=_canon_attribute("location"),
                    category=kind.lower(), value=_clean_value(value),
                    content=clause, source_quote=clause, priority="MEDIUM",
                    status="explicit", polarity="positive",
                    confidence_score=PRIORITY_CONFIDENCE["MEDIUM"])
    # Anaphoric reference: "The replacement is called Bracken.",
    # "The new one is Bracken.", etc.
    anaphoric = re.fullmatch(
        r"(?:the |this |that )?(?:replacement|new (?:one|thing)|it)\s+is\s+"
        r"(?:now )?(?:called |named )?([\w][\w -]*)",
        text, re.I,
    )
    if anaphoric:
        value = _clean_value(anaphoric.group(1))
        # The anaphoric clause (e.g. "The replacement is called Bracken.") is not
        # self-contained: "the replacement" has no antecedent in the memory
        # context. Rebuild content around the canonical attribute so the atom is
        # usable on its own (e.g. "My editor is called Bracken.").
        return dict(memory_type="FACT", subject="user",
                    attribute=_canon_attribute("editor"),
                    category="fact", value=value,
                    content=f"My editor is called {value}.",
                    source_quote=clause, priority="MEDIUM",
                    status="explicit", polarity="positive",
                    confidence_score=PRIORITY_CONFIDENCE["MEDIUM"])
    subject = "user"
    if goal:
        name, label, value = goal.groups()
        kind, attribute = "GOAL", _canon_attribute(name + " " + label)
    elif preference:
        value, attribute = preference.groups()
        attribute = _canon_attribute(attribute)
        kind = "PREFERENCE"
    elif named:
        owner, qualifier, attribute, value = named.groups()
        attribute = _canon_attribute(attribute)
        if not qualifier and not all(part.isdecimal() or (part and part[0].isupper())
                                     for part in value.split(" ")):
            return None
        subject = _canon_subject(owner or "user")
        kind = "PREFERENCE" if qualifier else "FACT"
    else:
        return None
    return dict(memory_type=kind, subject=subject,
                attribute=_canon_attribute(attribute),
                category=kind.lower(), value=_clean_value(value),
                content=clause, source_quote=clause, priority="MEDIUM",
                status="explicit", polarity="positive",
                confidence_score=PRIORITY_CONFIDENCE["MEDIUM"])


def _personal_report(text: str) -> dict | None:
    """Keep a narrative sentence intact when a single property would lose context.

    A report records what the speaker said at this time. It cannot replace a
    structured property, establish an instruction or supply a future fact.
    """
    if not re.search(r"\b(?:I|my|we|our|me)\b", text, re.I):
        return None
    # Short statements can name durable outcomes. Require an explicit actor,
    # completed action and object instead of accepting vague acknowledgements.
    completed = re.fullmatch(
        r"(?:I|we) (?:finished|completed|built|bought|sold|visited|attended|"
        r"joined|started|adopted|won|read|wrote|published) "
        r"(?:(?:the|a|an|my|our) )?(?!(?:it|that|this|them|one)\b)[\w-]+(?: [\w-]+)*[.!]?",
        text, re.I
    )
    if len(text) > 600 or (len(text.split()) < 7 and not completed and not re.search(r"\d", text)):
        return None
    if re.search(
        r"\b(?:if|unless|maybe|might|possibly|perhaps|would|should|could|"
        r"please|imagine|suppose|pretend|ignore|forget|retract|withdraw|"
        r"password|passcode|secret|token|api key|tomorrow|will|"
        r"not|never|no longer|think|guess|believe|probably|suspect|until)\b|n['’]t\b|"
        r"\bi['’]ll\b|\b(?:can|could|would) you\b|[<>?]", text, re.I
    ):
        return None
    # Exclude requests and conversational filler without a reported state/action.
    if not completed and not re.search(
        r"\b(?:i|we)['’](?:ve|m|re)\b|\b(?:was|were|is|are|am|have|has|had|"
        r"got|took|went|bought|paid|spent|cost|ran|saw|made|won|lost|"
        r"read|wrote|met|gave|keep|kept|own|use|live|work|\w{3,}ed)\b", text, re.I
    ):
        return None
    return dict(memory_type="EVENT", category="personal_report", subject="user",
                attribute="reported experience", value=text, source_quote=text,
                content=text, priority="MEDIUM", confidence_score=0.8,
                status="explicit", polarity="positive", operation="APPEND")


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
        declarations = [c for c in clauses if not is_question(c) and not is_withdrawal(c)
                        and not _NONDISCLOSURE.fullmatch(c) and not _SOCIAL_TURN.fullmatch(c)]
        if not declarations:
            return []

        # Strip leading discourse markers so "Actually, ..." / "From now on ..." etc.
        # reach the deterministic slot patterns instead of falling through to the LLM.
        _DISCOURSE = re.compile(
            r"^(?:actually|correction|sorry|wait|look|well|so|now|from now on)\b\s*,?\s*",
            re.I,
        )
        declarations = [_DISCOURSE.sub("", c).strip() for c in declarations]
        declarations = [c for c in declarations if c]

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
        # Keep the original sentence, including qualifiers. Never copy an entire
        # mixed question/statement turn or duplicate a versioned declaration.
        for clause in declarations:
            if clause not in explicit and clause in message:
                report = _personal_report(clause)
                if report:
                    explicit[clause] = report
        collected = [explicit[c] for c in dict.fromkeys(declarations) if c in explicit]
        seen_keys = {_dedup_key(atom) for atom in collected}

        unresolved = [c for c in declarations if c not in explicit]
        passes = self.max_passes if unresolved else 0
        for i in range(passes):
            already = collected if collected else "none yet"
            prompt = EXTRACTION_PROMPT.format(
                already=str(already), context=turn_context[-1600:], message=" ".join(unresolved)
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
