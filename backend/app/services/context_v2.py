"""Present an exact personal lookup as a source-backed field for the reader."""
import re

from ..config import settings
from .context import assemble_memory_context
from .extractor_v2 import _explicit_slot
from .retrieval import _focus_personal_lookup


def assemble_v2_context(items: list[dict], question: str, *, byte_budget: int | None = None):
    """Use only already eligible retrieval results. Keep general context for complex queries."""
    focused = _focus_personal_lookup(question, items)
    # Preserve any accompanying rules and avoid resolving ambiguity in presentation.
    if len(focused) == 1 and focused[0].get("direct_lookup"):
        atom = focused[0]["atom"]
        quote = atom.source_quote
        if (atom.is_confirmed and quote and quote == atom.content
                and re.match(r"^(?:my |i (?:now )?prefer )", quote, re.I)
                and re.match(r"^(?:what|which|who)\b", question.strip(), re.I)
                and "\n" not in quote and atom.value and atom.value in quote):
            slot = _explicit_slot(quote)
            if slot and all(slot[k] == getattr(atom, k)
                            for k in ("subject", "attribute", "memory_type", "value")):
                block = (
                    "The user provided this current information. "
                    "Answer with the complete matching value, including any numbers.\n"
                    f"User statement: {quote}\n"
                    f"Value: {atom.value}"
                )
                if (settings.context_max_atoms > 0 and len(block) <= settings.context_char_budget
                        and (byte_budget is None or len(block.encode()) <= byte_budget)):
                    return block, focused

    # Never cut a name, number or qualification in the middle of a record.
    kept, block = [], ""
    for item in items:
        trial, included = assemble_memory_context(kept + [item], truncate=False)
        if (len(included) == len(kept) + 1
                and (byte_budget is None or len(trial.encode()) <= byte_budget)):
            kept.append(item)
            block = trial
    return block, kept
