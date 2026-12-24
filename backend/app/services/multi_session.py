"""Helpers for selecting complementary evidence and checking explicit sums."""
from decimal import Decimal
import re

# Operation words should not displace the actual subjects of a comparison.
_FRAME = set("""
total altogether combined number amount sum average difference compared compare
overall across between spent spend paid pay cost price month year past last
recent few listed mentioned different distinct separate time together
""".split())


def topics(words):
    return words - _FRAME or words


def stems(words):
    # Match e.g. "hiking" and "hike" without changing exact property lookups.
    return {re.sub(r"(?<=\w{3})(?:ing|ed|e)$", "", word) for word in words}


def report_key(atom, text, *, for_coverage=False):
    """Ignore session boundaries only for ranking identical, dated reports."""
    when = getattr(atom, "valid_from", None)
    session = None if for_coverage and when else atom.session_id
    return (session, atom.is_confirmed, atom.memory_type,
            when.date() if when else None, text.casefold())


def evidence_order(ranked, terms, weights, tokens, top_k):
    """Discount repeats before top-k and reward coverage of new topics and sessions."""
    remaining = list(ranked)
    selected, covered, sessions, quotes = [], set(), set(), set()
    coverage = set()
    total = sum(weights[t] for t in sorted(weights)) or 1
    docs = {id(row): tokens(row["excerpt"]) for row in remaining}
    while remaining and len(selected) < top_k:
        def gain(row):
            atom = row["atom"]
            doc = docs[id(row)]
            matched = terms & doc
            novel = sum(weights[t] for t in sorted(matched - covered)) / total
            different = bool(matched and atom.session_id and atom.session_id not in sessions)
            repeated = report_key(atom, row["excerpt"]) in quotes
            # Limit the diversity bonus for weak matches and cap it for high scores.
            strength = min(1.0, max(0.0, row["relevance"]))
            return (atom.memory_type == "RULE", not repeated,
                    row["relevance"] + strength * (0.30 * novel + 0.14 * different))

        best = max(remaining, key=gain)
        # Only a complementary match may displace a repeated same-day report.
        if (best["atom"].memory_type != "RULE"
                and report_key(best["atom"], best["excerpt"], for_coverage=True) in coverage):
            missing = terms - covered
            alternatives = (r for r in remaining if missing & docs[id(r)])
            best = max(alternatives, key=gain, default=best)
        remaining.remove(best)
        selected.append(best)
        atom = best["atom"]
        covered.update(docs[id(best)])
        sessions.add(atom.session_id)
        quotes.add(report_key(atom, best["excerpt"]))
        coverage.add(report_key(atom, best["excerpt"], for_coverage=True))
    return selected + remaining


_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_PAYMENT = re.compile(
    r"(?:I|We) (?:paid|spent) ([$€£])(\d{1,12}(?:\.\d{1,2})?) (?:for|on) "
    rf"(.+?) (?:in|on) ({_MONTHS})\.?$", re.I
)


def expense_check(question, rows):
    """Only add distinct dated, directly quoted payments for the same purchase type."""
    if not re.search(r"\b(total|altogether|combined)\b", question, re.I):
        return ""
    if not re.search(r"\b(pay|paid|spend|spent)\b", question, re.I):
        return ""
    if re.search(r"\b(?:except|excluding|before|after|between|last|this|per|average)\b|\d", question, re.I):
        return ""
    if re.search(rf"\b(?:{_MONTHS})\b", question, re.I):
        return ""
    # A conjunction or list can name more than one purchase target; never sum a subset.
    if re.search(r"\b(?:and|or)\b|,", question, re.I):
        return ""
    months, amounts = set(), []
    currency = topic = None
    for row in rows:
        atom = row["atom"]
        if atom.memory_type == "RULE" or not re.search(r"[$€£]|\d|\b(?:paid|spent|cost|refund|discount|free|dollars?|euros?|pounds?)\b", atom.content, re.I):
            continue
        match = _PAYMENT.fullmatch(atom.content)
        if not match:
            return ""
        symbol, value, item, month = match.groups()
        item = re.sub(r"^(?:a|an|the) ", "", item.casefold())
        if not re.fullmatch(r"[a-z]+(?: [a-z]+){0,4}", item):
            return ""
        # Unrelated purchase types are evidence, but not part of the requested sum.
        if not re.search(r"\b" + re.escape(item) + r"s?\b", question, re.I):
            # A related item could be another payment in the requested category.
            if any(re.search(rf"\b{word}s?\b", question, re.I) for word in item.split()):
                return ""
            continue
        if (not atom.is_confirmed or atom.memory_type != "EVENT"
                or getattr(atom, "source_quote", None) != atom.content
                or month.casefold() in months
                or (currency and (symbol != currency or topic != item))):
            return ""
        currency, topic = symbol, item
        months.add(month.casefold())
        amounts.append(Decimal(value))
    if len(amounts) < 2:
        return ""
    return "Listed payments: " + " + ".join(map(str, amounts)) + f" = {currency}{sum(amounts)}"
