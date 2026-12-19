"""Construct the system prompt and track memories included in its character budget."""
from __future__ import annotations

from datetime import datetime, timezone

from ..config import settings
from ..models import MemoryAtom
from .extractor import _explicit_slot

SYSTEM_PROMPT = """\
You are a helpful, memory-aware assistant. A block of the user's memories is
provided below. Use it to ground your answers:

- Facts/preferences/goals/events are CURRENT unless marked otherwise.
- "Unconfirmed" memories are tentative: treat them as guesses, not facts.
- If the memory block conflicts with something the user says now, trust the
  user's latest statement and say you are updating that memory.
- If a fact the user needs is NOT in the memory block, say you don't know and
  ask a short clarifying question instead of guessing or inventing values.
- Never claim to remember something that is not present in the memory block.
- Do NOT mention that you have "memory" or a "memory block" to the user.
"""


def build_system_prompt(custom_instructions: str | None = None) -> str:
    prompt = SYSTEM_PROMPT
    if custom_instructions and custom_instructions.strip():
        prompt += (
            "\n\n## User instructions (follow these whenever they apply)\n"
            f"{custom_instructions.strip()}"
        )
    return prompt


def build_memory_context(atoms: list[dict], max_atoms: int | None = None) -> str:
    return assemble_memory_context(atoms, max_atoms)[0]


def direct_statement(content: str) -> str:
    """Use a compact field label only for a self-contained personal declaration."""
    slot = _explicit_slot(content)
    if not slot or slot["subject"] != "user" or slot["memory_type"] != "FACT":
        return content
    return f"User's current {slot['attribute']}: {slot['value']}"


def assemble_memory_context(atoms: list[dict], max_atoms: int | None = None, *,
                            truncate: bool = True) -> tuple[str, list[dict]]:
    limit = settings.context_max_atoms if max_atoms is None else max_atoms
    opening, closing = "<memory context>", "</memory context>"
    remaining = settings.context_char_budget - len(opening) - len(closing) - 1
    lines = [opening]
    included = []
    for item in atoms[:max(0, limit)]:
        atom = item["atom"]
        flag = "" if atom.is_confirmed else " (unconfirmed)"
        prefix = f"[{atom.memory_type.title()}|{atom.priority}]{flag} (since {_date(atom.valid_from)}): "
        content = atom.content
        # V2: prefer the clean preserved value over the verbose content sentence.
        if item.get("use_value"):
            content = atom.value
        # For a confirmed direct answer, metadata can be mistaken for the value.
        if item.get("direct_lookup") and atom.is_confirmed:
            prefix = ""
            content = direct_statement(content)
        space = remaining - len(prefix) - 1
        if space < 2:
            break
        if len(content) > space:
            if not truncate:
                continue
            content = content[:space-1] + "…"
        line = prefix + content
        lines.append(line)
        remaining -= len(line) + 1
        included.append(item)
    return ("\n".join([*lines, closing]) if included else ""), included


def _date(dt: datetime) -> str:
    if dt is None:
        return "unknown"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.strftime("%b %Y")
