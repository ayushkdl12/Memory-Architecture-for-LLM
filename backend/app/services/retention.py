"""Rule-based selective retention engine.

Deterministic, auditable retention policy (proposal Section 5 / R.5):

  Score(m,t) = a*I(m) + b*R(m,t) + c*F(m) + d*U(m)

  - I  importance (from priority)
  - R  recency: e^{-age/S}
  - F  access frequency: sigmoid over access_count
  - U  future utility (type-based prior)

- Non-retention-backbone types below the threshold tau are archived.
- RULE / CRITICAL atoms are always exempt (KEEP).
- EVENT atoms are archived after a threshold period unless high priority.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import settings
from ..demo import demo_user_id
from ..models import FactVersion, MemoryAtom, RetentionLog
from ..schemas import AtomOut

logger = logging.getLogger(__name__)

PRIORITY_IMPORTANCE = {
    "CRITICAL": 1.0,
    "HIGH": 0.8,
    "MEDIUM": 0.5,
    "LOW": 0.25,
}

TYPE_UTILITY = {
    "RULE": 0.9,
    "GOAL": 0.7,
    "PREFERENCE": 0.6,
    "FACT": 0.5,
    "EVENT": 0.3,
}


class RetentionManager:
    def __init__(
        self,
        db: Session,
        *,
        event_threshold_days: int = 30,
        score_threshold: float = 0.25,
        stale_unused_days: int = settings.retention_stale_unused_days,
        purge_grace_days: int = settings.retention_purge_grace_days,
        alpha: float = 0.4,
        beta: float = 0.3,
        gamma: float = 0.2,
        delta: float = 0.1,
        stability_days: float = 30.0,
    ):
        self.db = db
        self.event_threshold_days = event_threshold_days
        self.score_threshold = score_threshold
        self.stale_unused_days = stale_unused_days
        self.purge_grace_days = purge_grace_days
        self.alpha, self.beta, self.gamma, self.delta = alpha, beta, gamma, delta
        self.stability_days = stability_days

    # -- scoring -----------------------------------------------------------------
    def score(self, atom: MemoryAtom, now: datetime = None) -> float:
        now = now or datetime.now(timezone.utc)
        importance = PRIORITY_IMPORTANCE.get(atom.priority, 0.5)
        recency = math.exp(-_age_days(atom.valid_from, now) / self.stability_days)
        frequency = _frequency(atom.access_count)
        utility = TYPE_UTILITY.get(atom.memory_type, 0.4)

        return (
            self.alpha * importance
            + self.beta * recency
            + self.gamma * frequency
            + self.delta * utility
        )

    def is_exempt(self, atom: MemoryAtom) -> bool:
        # R.5.1: RULE atoms and CRITICAL priority are exempt from archiving.
        if atom.memory_type == "RULE":
            return True
        if atom.priority == "CRITICAL":
            return True
        return False

    def decision(self, atom: MemoryAtom, now: datetime = None) -> tuple[str, str | None]:
        """Return (action, reason)."""
        now = now or datetime.now(timezone.utc)
        # User-set expiry overrides everything; pinning overrides expiry
        # (a user who pins wants the memory kept).
        if atom.is_pinned:
            return "KEEP", "pinned by user; exempt from expiry and sweep"
        if atom.expires_at is not None and atom.expires_at <= now:
            return "ARCHIVE", f"expired on {atom.expires_at:%Y-%m-%d} per user request"
        if self.is_exempt(atom):
            return "KEEP", "RULE/CRITICAL exempt from archiving"

        # R.5.3: EVENT atoms past their threshold are archived.
        if atom.memory_type == "EVENT" and (now - atom.valid_from) > timedelta(
            days=self.event_threshold_days
        ):
            return "ARCHIVE", "EVENT older than threshold period"

        s = self.score(atom, now)
        if s < self.score_threshold:
            return "ARCHIVE", f"retention score {s:.2f} below threshold {self.score_threshold:.2f}"

        # Archive old non-essential atoms that have gone unused for months.
        # Keep HIGH-priority accessed facts and frequently referenced atoms (access_count >= 2).
        last_used = atom.updated_at or atom.valid_from
        if last_used is not None and last_used.tzinfo is None:
            last_used = last_used.replace(tzinfo=timezone.utc)
        if (
            self.stale_unused_days > 0
            and last_used is not None
            and (now - last_used) > timedelta(days=self.stale_unused_days)
            and (atom.access_count or 0) < 2
            and not (atom.priority == "HIGH" and (atom.access_count or 0) >= 1)
        ):
            return (
                "ARCHIVE",
                f"unused for >{self.stale_unused_days} days (stale low-utility memory)",
            )

        return "KEEP", f"retention score {s:.2f} >= threshold"

    # -- sweep -------------------------------------------------------------------
    def run_sweep(self, *, dry_run: bool = False, user_id=None) -> tuple[list[AtomOut], list[RetentionLog]]:
        now = datetime.now(timezone.utc)
        stmt = select(MemoryAtom).where(
            MemoryAtom.is_active.is_(True),
            MemoryAtom.retention_status == "ACTIVE",
        )
        if user_id is not None:
            stmt = stmt.where(MemoryAtom.user_id == user_id)
        atoms = self.db.scalars(stmt).all()

        archived: list[AtomOut] = []
        logs: list[RetentionLog] = []
        for atom in atoms:
            action, reason = self.decision(atom, now)
            score = self.score(atom, now)
            if action == "KEEP":
                if not dry_run:
                    self.db.add(
                        RetentionLog(
                            memory_id=atom.memory_id, action="KEEP",
                            reason=reason, score=round(score, 3),
                        )
                    )
                continue
            # ARCHIVE
            if not dry_run:
                atom.retention_status = "ARCHIVED"
                atom.is_active = False
                atom.valid_until = atom.valid_until or now
                atom.archived_at = atom.archived_at or now
                self.db.add(atom)
            archived.append(AtomOut.model_validate(atom))
            if not dry_run:
                self.db.add(
                    RetentionLog(
                        memory_id=atom.memory_id, action="ARCHIVE",
                        reason=reason, score=round(score, 3),
                    )
                )

        if not dry_run:
            self.db.flush()
            log_stmt = select(RetentionLog).order_by(RetentionLog.created_at.desc())
            if user_id is not None:
                log_stmt = (
                    select(RetentionLog)
                    .join(MemoryAtom, RetentionLog.memory_id == MemoryAtom.memory_id)
                    .where(MemoryAtom.user_id == user_id)
                    .order_by(RetentionLog.created_at.desc())
                )
            logs = self.db.scalars(log_stmt).all()
        return archived, logs


def expire_due_atoms(db: Session, now: datetime | None = None,
                     user_id=None) -> list[MemoryAtom]:
    """Archive every active memory whose user-set expiry has passed.

    Runs at the start of each chat turn and inside the retention sweep, so
    "remember X until <date>" memories disappear from retrieval automatically.
    Pinned atoms are exempt (the user chose to keep them indefinitely).

    Pass ``user_id`` from request-scoped callers; omit it only for
    maintenance paths that intentionally span all users.
    """
    now = now or datetime.now(timezone.utc)
    stmt = select(MemoryAtom).where(
        MemoryAtom.is_active.is_(True),
        MemoryAtom.retention_status == "ACTIVE",
        MemoryAtom.is_pinned.is_(False),
        MemoryAtom.expires_at.is_not(None),
        MemoryAtom.expires_at <= now,
    )
    if user_id is not None:
        stmt = stmt.where(MemoryAtom.user_id == user_id)
    due = db.scalars(stmt).all()
    expired: list[MemoryAtom] = []
    for atom in due:
        atom.retention_status = "ARCHIVED"
        atom.is_active = False
        atom.valid_until = atom.valid_until or now
        atom.archived_at = atom.archived_at or now
        db.add(
            RetentionLog(
                memory_id=atom.memory_id,
                action="ARCHIVE",
                reason=f"expired on {atom.expires_at:%Y-%m-%d} per user request",
                score=round(0.0, 3),
            )
        )
        expired.append(atom)
    if due:
        db.flush()
    return expired


def restore_eligibility(atom: MemoryAtom, now: datetime | None = None) -> str | None:
    """Return why an atom must not be reactivated, or None when it may be.

    Only ARCHIVED memories are eligible: superseded/withdrawn versions are
    historical fact history, and expired memories need a renewed expiry
    rather than a plain restore.
    """
    now = now or datetime.now(timezone.utc)
    if atom.retention_status == "IGNORED":
        return "atom was ignored by the user"
    if not atom.is_active and atom.retention_status != "ARCHIVED":
        return "superseded or withdrawn atom: create a new memory instead"
    if atom.expires_at is not None:
        expires = atom.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires <= now:
            return "atom has expired: set a new expiry or create a new memory"
    return None


def _age_days(dt: datetime, now: datetime) -> float:
    if dt is None:
        return 0.0
    return max(0.0, (now - dt).total_seconds() / 86400.0)


def auto_archive(db: Session, now: datetime | None = None,
                 user_id=None) -> list[MemoryAtom]:
    """Lightweight per-turn retention pass.

    Archives atoms the policy no longer wants kept (stale EVENT atoms past the
    threshold period, and non-exempt atoms whose retention score fell below the
    threshold). Unlike ``run_sweep`` it does *not* emit KEEP logs, so the
    retention log only reflects real archiving actions and does not spam a log
    row per active memory on every chat turn.

    Pass ``user_id`` from request-scoped callers; omit it only for
    maintenance paths that intentionally span all users.
    """
    now = now or datetime.now(timezone.utc)
    manager = RetentionManager(db)
    stmt = select(MemoryAtom).where(
        MemoryAtom.is_active.is_(True),
        MemoryAtom.retention_status == "ACTIVE",
        MemoryAtom.is_pinned.is_(False),
    )
    if user_id is not None:
        stmt = stmt.where(MemoryAtom.user_id == user_id)
    archivable = db.scalars(stmt).all()

    archived: list[MemoryAtom] = []
    for atom in archivable:
        action, reason = manager.decision(atom, now)
        if action != "ARCHIVE":
            continue
        atom.retention_status = "ARCHIVED"
        atom.is_active = False
        atom.valid_until = atom.valid_until or now
        atom.archived_at = atom.archived_at or now
        db.add(
            RetentionLog(
                memory_id=atom.memory_id,
                action="ARCHIVE",
                reason=reason,
                score=round(manager.score(atom, now), 3),
            )
        )
        archived.append(atom)

    if archived:
        db.flush()
    return archived


def purge_expired_archives(
    db: Session,
    *,
    grace_days: int | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    user_id=None,
    allow_when_disabled: bool = False,
) -> list:
    """Permanently delete ARCHIVED non-exempt atoms past the grace period.

    Permanent deletion is disabled unless ``retention_purge_enabled`` is set
    (or a test/maintenance caller passes ``allow_when_disabled``). The grace
    period is measured from ``archived_at``; ``valid_until`` is only a legacy
    fallback, since it records fact history rather than archival time.

    Pass ``user_id`` from any request-scoped caller so a single user's turn
    can never delete another user's memories. Omit it only for maintenance
    paths (startup/offline cleanup) that intentionally span all users.
    """
    now = now or datetime.now(timezone.utc)
    if not allow_when_disabled and not settings.retention_purge_enabled:
        return []
    days = settings.retention_purge_grace_days if grace_days is None else grace_days
    if days <= 0:
        return []
    cutoff = now - timedelta(days=days)
    stmt = select(MemoryAtom).where(
        MemoryAtom.retention_status == "ARCHIVED",
        MemoryAtom.is_active.is_(False),
        MemoryAtom.is_pinned.is_(False),
        MemoryAtom.memory_type != "RULE",
        MemoryAtom.priority != "CRITICAL",
    )
    if user_id is not None:
        stmt = stmt.where(MemoryAtom.user_id == user_id)
    candidates = db.scalars(stmt).all()

    purged_ids = []
    for atom in candidates:
        # Legacy rows archived before archived_at existed fall back to the
        # historical timestamps; new rows always use the archive timestamp.
        archived_at = (atom.archived_at or atom.valid_until
                       or atom.updated_at or atom.created_at)
        if archived_at is None:
            continue
        if archived_at.tzinfo is None:
            archived_at = archived_at.replace(tzinfo=timezone.utc)
        if archived_at <= cutoff:
            purged_ids.append(atom.memory_id)
            if not dry_run:
                db.execute(
                    delete(FactVersion).where(
                        (FactVersion.old_memory_id == atom.memory_id)
                        | (FactVersion.new_memory_id == atom.memory_id)
                    )
                )
                db.delete(atom)

    if purged_ids and not dry_run:
        db.flush()
    return purged_ids


def _frequency(access_count: int) -> float:
    # sigmoid squashed into (0, 1): ~frequent access -> utility
    return 1.0 / (1.0 + math.exp(-0.5 * (access_count - 3)))


def _session_idle_hours(title: str, explicit: int | None = None) -> int:
    """Idle threshold for a session: LoCoMo conversations archive after 2 days,
    everything else after the default (1 week). An explicit value (used by
    tests) wins."""
    if explicit is not None:
        return explicit
    if title.startswith("LoCoMo"):
        return settings.retention_idle_locomo_hours
    return settings.retention_idle_hours


def archive_idle_sessions(
    db: Session,
    now: datetime | None = None,
    idle_hours: int | None = None,
    exclude_session_id=None,
    user_id=None,
) -> list[MemoryAtom]:
    """Archive unpinned, noncritical events after their session goes idle.

    Durable facts, preferences, goals and rules still participate in cross-session
    recall. Explicit expiry and score-based archiving are handled separately.

    ``user_id`` selects whose sessions are considered; it defaults to the demo
    user for backwards compatibility, and request-scoped callers must pass the
    authenticated user instead.
    """
    from ..models import ChatSession

    now = now or datetime.now(timezone.utc)

    sessions = db.execute(
        select(ChatSession.session_id, ChatSession.title, ChatSession.updated_at).where(
            ChatSession.user_id == (user_id or demo_user_id()),
        )
    ).all()
    idle_ids: list[tuple] = []
    for session_id, title, updated_at in sessions:
        if exclude_session_id is not None and session_id == exclude_session_id:
            continue
        if updated_at < now - timedelta(
            hours=_session_idle_hours(title, idle_hours)
        ):
            idle_ids.append((session_id, _session_idle_hours(title, idle_hours)))
    if not idle_ids:
        return []

    archivable: list[MemoryAtom] = []
    idle_hours_by_session = dict(idle_ids)
    session_order = {sid: i for i, (sid, _h) in enumerate(idle_ids)}
    for atom in db.scalars(
        select(MemoryAtom).where(
            MemoryAtom.session_id.in_(idle_hours_by_session.keys()),
            MemoryAtom.memory_type == "EVENT",
            MemoryAtom.is_active.is_(True),
            MemoryAtom.retention_status == "ACTIVE",
            MemoryAtom.is_pinned.is_(False),
        )
    ).all():
        if RetentionManager(db).is_exempt(atom):
            continue
        atom.retention_status = "ARCHIVED"
        atom.is_active = False
        atom.archived_at = atom.archived_at or now
        db.add(
            RetentionLog(
                memory_id=atom.memory_id,
                action="ARCHIVE",
                reason=f"session idle for > {idle_hours_by_session[atom.session_id]} hours",
                score=round(0.0, 3),
            )
        )
        archivable.append(atom)

    archivable.sort(key=lambda a: session_order.get(a.session_id, 0))
    if archivable:
        db.flush()
    return archivable


def reactivate_session_atoms(db: Session, session_id, user_id=None) -> list[MemoryAtom]:
    """Make a session's atoms active again when that session is resumed.

    Reverses ``archive_idle_sessions`` for one session: atoms that were
    archived purely because the session went idle are set back to ACTIVE so
    they participate in retrieval again. Atoms archived by other policies
    (user-set expiry, stale EVENT, low score) stay archived.
    """
    return _restore_idle_atoms(db, MemoryAtom.session_id == session_id, user_id=user_id)


def restore_legacy_idle_facts(db: Session) -> list[MemoryAtom]:
    """Reconcile durable facts archived by the former session-idle policy."""
    return _restore_idle_atoms(db, MemoryAtom.memory_type.in_(["FACT", "PREFERENCE", "GOAL"]))


def _restore_idle_atoms(db: Session, scope, user_id=None) -> list[MemoryAtom]:
    now = datetime.now(timezone.utc)
    manager = RetentionManager(db)
    candidates = db.scalars(select(MemoryAtom).where(
        scope, MemoryAtom.user_id == (user_id or demo_user_id()), MemoryAtom.retention_status == "ARCHIVED",
        MemoryAtom.is_active.is_(False), MemoryAtom.valid_until.is_(None),
    ).order_by(MemoryAtom.valid_from.desc(), MemoryAtom.memory_id.desc())).all()
    restored = []
    for atom in candidates:
        last = db.scalar(select(RetentionLog.reason).where(
            RetentionLog.memory_id == atom.memory_id, RetentionLog.action == "ARCHIVE",
        ).order_by(RetentionLog.created_at.desc()).limit(1))
        if not (last or "").startswith("session idle") or manager.decision(atom, now)[0] != "KEEP":
            continue
        if atom.memory_type != "EVENT":
            siblings = select(MemoryAtom.memory_id).where(
                MemoryAtom.user_id == atom.user_id, MemoryAtom.subject == atom.subject,
                MemoryAtom.attribute == atom.attribute, MemoryAtom.memory_type != "EVENT",
                MemoryAtom.memory_id != atom.memory_id,
                (MemoryAtom.is_active.is_(True)) | (MemoryAtom.valid_from >= atom.valid_from),
            ).limit(1)
            if db.scalar(siblings) is not None:
                continue
        atom.retention_status = "ACTIVE"
        atom.is_active = True
        db.add(RetentionLog(memory_id=atom.memory_id, action="KEEP",
                            reason="restored eligible idle memory", score=round(manager.score(atom,now),3)))
        db.flush()
        restored.append(atom)
    return restored
