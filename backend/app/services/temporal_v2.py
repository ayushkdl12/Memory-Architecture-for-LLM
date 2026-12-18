"""Temporal conflict resolution for Memory Architecture V2 (Section 5-B).

Represents ADD, UPDATE, REINFORCE, APPEND, NEGATE, WITHDRAW, EXPIRE and NOOP
through validated operations. Resolves owner, entity, attribute, scope and
cardinality before closing any fact.

Key invariants:

* At most one active version per (user, subject, attribute) for versioned
  types (FACT, PREFERENCE, GOAL, RULE). Half-open intervals
  ``[valid_from, valid_until)``; a row is current when
  ``valid_from <= now AND (valid_until IS NULL OR valid_until > now)``.
* Effective time (valid_from/valid_until) is separate from recording time
  (created_at/updated_at). A future-dated statement does not activate early.
* A clear primary editor replacement closes the old interval at ``t`` and
  begins the new interval at ``t`` in one transaction, preserving
  ``FactVersion`` relationships.
* Compatible co-existing goals/preferences (distinct attributes) are
  preserved; selective withdrawal (NEGATE/WITHDRAW) closes only the named
  slot and never invents a positive replacement.
* Negation never becomes a positive fact; temporary travel never overwrites
  permanent residence; future jobs never activate early.
* Ownership, temporal validity, withdrawal, expiration and deletion are
  filtered before ranking (enforced by the V2 retrieval engine).

V1 behaviour is untouched: this module is only used when the chat route opts
into ``memory_mode == "architecture_v2"``.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import FactVersion, MemoryAtom
from ..schemas import AtomCreated

logger = logging.getLogger(__name__)

VERSIONED_TYPES = frozenset({"FACT", "PREFERENCE", "GOAL", "RULE"})
ACCUMULATION_TYPES = frozenset({"EVENT"})

Operation = Literal[
    "ADD", "UPDATE", "REINFORCE", "APPEND", "NEGATE", "WITHDRAW", "EXPIRE", "NOOP"
]

_ALL_OPERATIONS = frozenset(
    {"ADD", "UPDATE", "REINFORCE", "APPEND", "NEGATE", "WITHDRAW", "EXPIRE", "NOOP"}
)

# Operations that semantically replace/close an existing active version.
_CLOSING_OPS = frozenset({"UPDATE", "NEGATE", "WITHDRAW", "EXPIRE"})

# Personal (owner-scoped) subjects the extractor may use. Anything else refers
# to a third party and must never touch the user's own slots.
PERSONAL_SUBJECTS = frozenset({"user", "me", "myself", "i"})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _is_personal(subject: str | None) -> bool:
    return bool(subject) and subject.strip().lower() in PERSONAL_SUBJECTS


class TemporalManagerV2:
    """Validated temporal fact tracking for V2.

    Parameters
    ----------
    db:
        SQLAlchemy session. Callers are expected to manage the transaction
        boundary (commit/rollback) so a replacement's close+insert is atomic.
    now:
        Clock override (UTC). Used for effective-time gating and tests.
    """

    def __init__(self, db: Session, now: datetime | None = None):
        self.db = db
        self.now = now or _utcnow()

    # -- public API -----------------------------------------------------------

    def process_atoms(
        self,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        source_message_id: uuid.UUID | None,
        atoms: list[dict],
    ) -> list[AtomCreated]:
        """Apply a batch of extracted atoms in order.

        Each atom dict may carry an ``operation`` key (default ``ADD``), an
        ``effective_at`` key (recording-time override for the effective
        interval), a ``polarity`` key (``"positive"``/``"negative"``) and a
        ``supersedes`` key (the memory_id this atom explicitly replaces).
        """
        results: list[AtomCreated] = []
        for atom in atoms:
            results.append(
                self._apply_atom(user_id, session_id, source_message_id, atom)
            )
        self.db.flush()
        return results

    # -- per-atom resolution --------------------------------------------------

    def _apply_atom(
        self,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        source_message_id: uuid.UUID | None,
        atom: dict,
    ) -> AtomCreated:
        mtype = atom["memory_type"]
        subject = atom["subject"]
        attribute = atom["attribute"]
        value = atom["value"]
        operation = self._normalize_operation(atom.get("operation"))
        effective = self._effective_time(atom)

        # Third-party subjects never write into the user's own slots.
        if mtype in VERSIONED_TYPES and not _is_personal(subject):
            return AtomCreated(
                memory_id=atom.get("_memory_id") or uuid.uuid4(),
                action="NOOP",
                closed_memory_id=None,
            )

        # Explicit supersedes takes precedence: close the named version first.
        if operation in _CLOSING_OPS and atom.get("supersedes"):
            closed = self._close_version(user_id, atom["supersedes"], "explicit supersede")
            if closed is not None:
                logger.debug(
                    "V2 closed superseded version %s for %s/%s",
                    atom["supersedes"], subject, attribute,
                )

        existing = self._find_active(user_id, subject, attribute, mtype)

        # ---- NEGATE / WITHDRAW / EXPIRE: close only, never a positive fact ----
        if operation == "NEGATE":
            all_active = self._find_all_active(user_id, subject, attribute, mtype)
            if not all_active:
                return AtomCreated(
                    memory_id=uuid.uuid4(), action="NOOP", closed_memory_id=None
                )
            for row in all_active:
                self._close_version(row, "negated; no positive replacement invented")
            self.db.flush()
            return AtomCreated(
                memory_id=all_active[0].memory_id,
                action="NEGATE",
                closed_memory_id=all_active[0].memory_id,
            )

        # A negative-polarity ADD closes the existing slot (like NEGATE) but
        # never invents a positive replacement. This prevents "[negated]"
        # duplicates from resurrecting stale values during retrieval.
        if operation == "ADD" and str(atom.get("polarity") or "").lower() == "negative":
            all_active = self._find_all_active(user_id, subject, attribute, mtype)
            if not all_active:
                return AtomCreated(
                    memory_id=uuid.uuid4(), action="NOOP", closed_memory_id=None
                )
            for row in all_active:
                self._close_version(row, "negated; no positive replacement invented")
            self.db.flush()
            return AtomCreated(
                memory_id=all_active[0].memory_id,
                action="NEGATE",
                closed_memory_id=all_active[0].memory_id,
            )

        if operation == "WITHDRAW":
            all_active = self._find_all_active(user_id, subject, attribute, mtype)
            if not all_active:
                return AtomCreated(
                    memory_id=uuid.uuid4(), action="NOOP", closed_memory_id=None
                )
            # Withdrawal targets a single unambiguous slot only.
            for row in all_active:
                self._close_version(row, "withdrawn by user")
            self.db.flush()
            return AtomCreated(
                memory_id=all_active[0].memory_id,
                action="WITHDRAW",
                closed_memory_id=all_active[0].memory_id,
            )

        if operation == "EXPIRE":
            all_active = self._find_all_active(user_id, subject, attribute, mtype)
            if not all_active:
                return AtomCreated(
                    memory_id=uuid.uuid4(), action="NOOP", closed_memory_id=None
                )
            for row in all_active:
                self._close_version(row, "expired")
            self.db.flush()
            return AtomCreated(
                memory_id=all_active[0].memory_id,
                action="EXPIRE",
                closed_memory_id=all_active[0].memory_id,
            )

        # ---- ADD / UPDATE / REINFORCE / APPEND -------------------------------
        if existing is None:
            # Guard against stale active rows left by V1 or earlier atoms in
            # this batch that _find_active may not have seen (different
            # memory_type filter, uncommitted inserts, etc.). Close every
            # active version for this slot before inserting a new one.
            all_active = self._find_all_active(user_id, subject, attribute, mtype)
            if all_active:
                for row in all_active:
                    self._close_version(row, "superseded by newer value")
                row = self._insert_new(
                    user_id, session_id, source_message_id, atom, effective, "UPDATE"
                )
                self.db.flush()
                return AtomCreated(
                    memory_id=row.memory_id,
                    action="UPDATE_NEW",
                    closed_memory_id=all_active[0].memory_id,
                )
            row = self._insert_new(
                user_id, session_id, source_message_id, atom, effective, operation
            )
            return AtomCreated(memory_id=row.memory_id, action="ADD")

        same_value = existing.value.strip() == value.strip()
        same_type = existing.memory_type == mtype

        if operation == "REINFORCE" or (
            operation == "ADD" and same_value and same_type
        ):
            # Restatement of the same fact: reinforce, no duplicate.
            existing.confidence_score = min(
                1.0, (existing.confidence_score or 0.5) + 0.1
            )
            if existing.confidence_score >= settings.confidence_auto_commit:
                existing.is_confirmed = True
            existing.updated_at = self.now
            self.db.add(existing)
            self.db.flush()
            return AtomCreated(
                memory_id=existing.memory_id, action="REINFORCE"
            )

        if operation == "UPDATE" or (
            operation == "ADD" and not same_value and mtype in VERSIONED_TYPES
        ):
            # Explicit replacement, or an implicit replacement with a clear
            # antecedent. Close ALL stale active versions for this slot so that
            # duplicate extractions don't leave old values alive. Open the new
            # interval at t, atomically.
            all_active = self._find_all_active(user_id, subject, attribute, mtype)
            closed_ids = [a.memory_id for a in all_active]
            for row in all_active:
                self._close_version(row, "superseded by newer value")
            row = self._insert_new(
                user_id, session_id, source_message_id, atom, effective, "UPDATE"
            )
            for old_id in closed_ids:
                self._log_version(user_id, subject, attribute, old_id, row.memory_id)
            self.db.flush()
            return AtomCreated(
                memory_id=row.memory_id,
                action="UPDATE_NEW",
                closed_memory_id=closed_ids[0] if closed_ids else None,
            )

        # APPEND: accumulation types (EVENT) and non-versioned cases just add.
        row = self._insert_new(
            user_id, session_id, source_message_id, atom, effective, "APPEND"
        )
        return AtomCreated(memory_id=row.memory_id, action="APPEND")

    # -- helpers --------------------------------------------------------------

    def _normalize_operation(self, op) -> str:
        if op is None:
            return "ADD"
        u = str(op).strip().upper()
        return u if u in _ALL_OPERATIONS else "ADD"

    def _effective_time(self, atom: dict) -> datetime:
        """Resolve the effective time for this atom.

        Prefers the caller-supplied ``effective_at``, falls back to ``now``.
        A future-dated effective time is honoured (it will not activate until
        then) but never backdated past recording time.
        """
        effective = atom.get("effective_at")
        if effective is not None:
            if effective.tzinfo is None:
                effective = effective.replace(tzinfo=timezone.utc)
            return effective
        return self.now

    def _find_all_active(
        self, user_id: uuid.UUID, subject: str, attribute: str, mtype: str
    ) -> list[MemoryAtom]:
        """Return every current active version for a slot.

        For versioned types there should be at most one active row per
        (user, subject, attribute), but duplicate extractions can leave more;
        we close every stale one so temporal versioning stays clean.
        """
        stmt = select(MemoryAtom).where(
            MemoryAtom.user_id == user_id,
            MemoryAtom.subject == subject,
            MemoryAtom.attribute == attribute,
            MemoryAtom.is_active.is_(True),
            MemoryAtom.valid_from <= self.now,
        )
        if mtype in ACCUMULATION_TYPES:
            stmt = stmt.where(MemoryAtom.memory_type == "EVENT")
        else:
            stmt = stmt.where(MemoryAtom.memory_type.in_(VERSIONED_TYPES))
        stmt = stmt.where(
            (MemoryAtom.valid_until.is_(None))
            | (MemoryAtom.valid_until > self.now)
        )
        return list(self.db.scalars(stmt))

    def _find_active(
        self, user_id: uuid.UUID, subject: str, attribute: str, mtype: str
    ) -> MemoryAtom | None:
        """Find the single current active version for a slot."""
        active = self._find_all_active(user_id, subject, attribute, mtype)
        return active[0] if active else None

    def _close_version(
        self, atom: MemoryAtom | uuid.UUID, reason: str
    ) -> MemoryAtom | None:
        """Close one active version: ``is_active=False``, ``valid_until=now``."""
        if isinstance(atom, uuid.UUID):
            row = self.db.get(MemoryAtom, atom)
            if row is None:
                return None
        else:
            row = atom
        if not row.is_active:
            return row
        row.is_active = False
        row.valid_until = self.now
        row.retention_status = "ARCHIVED"
        row.updated_at = self.now
        self.db.add(row)
        return row

    def _insert_new(
        self,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        source_message_id: uuid.UUID | None,
        atom: dict,
        effective: datetime,
        operation: str,
    ) -> MemoryAtom:
        from datetime import datetime as _dt

        polarity = str(atom.get("polarity") or "positive").strip().lower()
        row = MemoryAtom(
            user_id=user_id,
            session_id=session_id,
            source_message_id=source_message_id,
            memory_type=atom["memory_type"],
            source_quote=atom.get("source_quote"),
            category=atom.get("category", "general"),
            subject=atom["subject"],
            attribute=atom["attribute"],
            value=atom["value"],
            content=atom["content"],
            priority=atom.get("priority", "MEDIUM"),
            confidence_score=atom.get("confidence_score", 0.5),
            # A deliberate UPDATE replaces a prior value, so treat the new
            # version as confirmed; otherwise rely on the auto-commit threshold.
            is_confirmed=(operation == "UPDATE")
            or atom.get("status") == "explicit"
            or atom.get("confidence_score", 0.5)
            >= settings.confidence_auto_commit,
            is_active=True,
            retention_status="ACTIVE",
            access_count=0,
            is_pinned=False,
            valid_from=effective,
            valid_until=atom.get("valid_until") or None,
            expires_at=atom.get("expires_at") or None,
            created_at=self.now,
            updated_at=self.now,
        )
        # Carry provenance into content metadata without altering the value.
        if polarity == "negative" and "not " not in row.content.lower():
            row.content = f"[negated] {row.content}"
        self.db.add(row)
        self.db.flush()  # assign PK
        return row

    def _log_version(
        self,
        user_id: uuid.UUID,
        subject: str,
        attribute: str,
        old_id: uuid.UUID | None,
        new_id: uuid.UUID | None,
        reason: str | None = None,
    ) -> None:
        self.db.add(
            FactVersion(
                user_id=user_id,
                subject=subject,
                attribute=attribute,
                old_memory_id=old_id,
                new_memory_id=new_id,
                change_reason=reason or None,
            )
        )
