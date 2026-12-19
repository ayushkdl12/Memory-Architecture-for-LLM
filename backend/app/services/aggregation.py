"""Evidence selection for multi-event questions, after eligibility filtering."""
import re

AGGREGATE_QUERY = re.compile(
    r"\b(?:how many|how much|total|combined|altogether|difference|compar(?:e|ed|ing)|"
    r"average|sum|left|remaining|more than|less than|percentage|increase|decrease|"
    r"higher|lower|faster|longer|shorter|in all)\b", re.I
)
_QUANTITY = re.compile(
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half|dozen)\b", re.I
)
_UNCERTAIN = re.compile(r"\b(?:if|might|would|could|instead|actually|correction|except)\b", re.I)


def evidence(atom, overlap):
    """Prefer assertions over requests. Preserve qualifications and original wording."""
    text = atom.content
    if atom.memory_type == "RULE":
        return text, 0
    if not atom.is_confirmed:
        return text, -0.17

    def quality(line):
        if line.endswith("?"):
            return -0.5
        if _UNCERTAIN.search(line):
            return 0
        return (0.12 if _QUANTITY.search(line) else 0) + (
            0.06 if re.search(r"\b(i|we|my|our)\b", line, re.I) else 0)

    # A mixed turn can contain a long request alongside a short personal report.
    # Drop only standalone questions, never a correction or a second assertion.
    if getattr(atom, "category", None) == "personal_report" and not _UNCERTAIN.search(text):
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
        facts = [s for s in sentences if not s.endswith("?")]
        if len(facts) == 1 and overlap(facts[0]) and re.search(r"\b(I|we|my|our)\b", facts[0], re.I):
            text = facts[0]
    return text, quality(text)


def instruction(question):
    for pattern, cue in (
        (r"\baverage\b", "Divide the sum by the number of observations."),
        (r"\bpercentage of\b", "Divide the part by the whole and multiply by 100."),
        (r"\b(higher|lower|more|less|longer|shorter|faster)\b", "Compare matching quantities."),
        (r"\b(difference|left|remaining|increase|decrease|save)\b", "Subtract matching quantities."),
        (r"\b(total|combined|altogether|sum)\b", "Add matching amounts once. Exclude subtotals."),
    ):
        if re.search(pattern, question, re.I):
            return cue
    return "Count distinct matches or sum matching quantities."
