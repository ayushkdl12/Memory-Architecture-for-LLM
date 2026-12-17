from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.demo import get_or_create_demo_user
from app.models import ChatSession, MemoryAtom, RetentionLog
from app.services.retention import (
    RetentionManager,
    archive_idle_sessions,
    reactivate_session_atoms,
)

NOW = datetime.now(timezone.utc)


def _atom(db, user_id, *, mtype, priority, valid_from, value="v", access_count=0,
          session_id=None, attribute="x"):
    row = MemoryAtom(
        user_id=user_id,
        session_id=session_id,
        memory_type=mtype,
        category="c",
        subject="user",
        attribute=attribute,
        value=value,
        content="some memory content",
        priority=priority,
        is_active=True,
        retention_status="ACTIVE",
        access_count=access_count,
        valid_from=valid_from,
    )
    db.add(row)
    db.flush()
    return row


def test_rule_always_kept(db):
    user = get_or_create_demo_user(db)
    m = _atom(db, user.user_id, mtype="RULE", priority="MEDIUM",
              valid_from=NOW - timedelta(days=500))
    mgr = RetentionManager(db, event_threshold_days=30, score_threshold=0.25)
    action, _ = mgr.decision(m, NOW)
    assert action == "KEEP"


def test_critical_always_kept(db):
    user = get_or_create_demo_user(db)
    m = _atom(db, user.user_id, mtype="EVENT", priority="CRITICAL",
             value="v", valid_from=NOW - timedelta(days=500))
    mgr = RetentionManager(db, event_threshold_days=30, score_threshold=0.25)
    action, _ = mgr.decision(m, NOW)
    assert action == "KEEP"


def test_old_event_archived(db):
    user = get_or_create_demo_user(db)
    m = _atom(db, user.user_id, mtype="EVENT", priority="LOW",
             value="v", valid_from=NOW - timedelta(days=60))
    mgr = RetentionManager(db, event_threshold_days=30, score_threshold=0.25)
    action, _ = mgr.decision(m, NOW)
    assert action == "ARCHIVE"


def test_recent_atom_kept(db):
    user = get_or_create_demo_user(db)
    m = _atom(db, user.user_id, mtype="FACT", priority="HIGH",
             value="v", valid_from=NOW)
    mgr = RetentionManager(db, event_threshold_days=30, score_threshold=0.25)
    action, _ = mgr.decision(m, NOW)
    assert action == "KEEP"


def test_sweep_archives_and_logs(db):
    user = get_or_create_demo_user(db)
    keep = _atom(db, user.user_id, mtype="RULE", priority="HIGH",
                 valid_from=NOW - timedelta(days=500))
    arch = _atom(db, user.user_id, mtype="EVENT", priority="LOW",
                 value="w", valid_from=NOW - timedelta(days=60))

    mgr = RetentionManager(db, event_threshold_days=30, score_threshold=0.25)
    archived, logs = mgr.run_sweep(dry_run=False)
    db.flush()

    assert arch.memory_id in [a.memory_id for a in archived]
    assert arch.retention_status == "ARCHIVED"
    assert arch.is_active is False
    assert keep.retention_status == "ACTIVE"

    log_rows = db.scalars(select(RetentionLog)).all()
    assert any(l.memory_id == arch.memory_id and l.action == "ARCHIVE" for l in log_rows)


def _idle_session(db, user_id, days_idle, title="Old trip"):
    session = ChatSession(
        user_id=user_id,
        title=title,
        created_at=NOW - timedelta(days=days_idle + 1),
        updated_at=NOW - timedelta(days=days_idle),
    )
    db.add(session)
    db.flush()
    return session


def test_idle_session_atoms_archived_and_current_session_excluded(db):
    user = get_or_create_demo_user(db)
    idle = _idle_session(db, user.user_id, days_idle=3)
    fresh = _idle_session(db, user.user_id, days_idle=0, title="Active now")
    idle_atom = _atom(db, user.user_id, mtype="EVENT", priority="HIGH",
                      valid_from=NOW - timedelta(days=3), session_id=idle.session_id,
                      attribute="pref")
    fresh_atom = _atom(db, user.user_id, mtype="EVENT", priority="HIGH",
                       valid_from=NOW, session_id=fresh.session_id,
                       attribute="note")
    rule_atom = _atom(db, user.user_id, mtype="RULE", priority="MEDIUM",
                      valid_from=NOW - timedelta(days=90),
                      session_id=idle.session_id, value="never window seat",
                      attribute="seat")

    archived = archive_idle_sessions(db, now=NOW, idle_hours=24,
                                     exclude_session_id=fresh.session_id)

    assert idle_atom.memory_id in [a.memory_id for a in archived]
    assert idle_atom.retention_status == "ARCHIVED"
    assert idle_atom.is_active is False
    assert fresh_atom.retention_status == "ACTIVE"
    assert rule_atom.retention_status == "ACTIVE", "RULE memories stay active"

    log_rows = db.scalars(select(RetentionLog)).all()
    assert any(
        l.memory_id == idle_atom.memory_id
        and l.action == "ARCHIVE"
        and l.reason.startswith("session idle")
        for l in log_rows
    )


def _second_user(db):
    import uuid

    from app.models import User

    other = User(user_id=uuid.uuid4(), name="Other User")
    db.add(other)
    db.flush()
    return other


def test_expire_due_atoms_is_user_scoped(db):
    from app.services.retention import expire_due_atoms

    user = get_or_create_demo_user(db)
    other = _second_user(db)
    mine = _atom(db, user.user_id, mtype="FACT", priority="MEDIUM",
                 valid_from=NOW - timedelta(days=5), attribute="exp_mine")
    theirs = _atom(db, other.user_id, mtype="FACT", priority="MEDIUM",
                   valid_from=NOW - timedelta(days=5), attribute="exp_theirs")
    for atom in (mine, theirs):
        atom.expires_at = NOW - timedelta(days=1)
    db.flush()

    expired = expire_due_atoms(db, now=NOW, user_id=user.user_id)
    assert mine.memory_id in [a.memory_id for a in expired]
    assert mine.retention_status == "ARCHIVED"
    assert theirs.memory_id not in [a.memory_id for a in expired]
    assert theirs.retention_status == "ACTIVE"


def test_auto_archive_is_user_scoped(db):
    from app.services.retention import auto_archive

    user = get_or_create_demo_user(db)
    other = _second_user(db)
    mine = _atom(db, user.user_id, mtype="EVENT", priority="LOW",
                 valid_from=NOW - timedelta(days=500), attribute="stale_mine")
    theirs = _atom(db, other.user_id, mtype="EVENT", priority="LOW",
                   valid_from=NOW - timedelta(days=500), attribute="stale_theirs")
    db.flush()

    archived = auto_archive(db, now=NOW, user_id=user.user_id)
    assert mine.memory_id in [a.memory_id for a in archived]
    assert mine.retention_status == "ARCHIVED"
    assert theirs.memory_id not in [a.memory_id for a in archived]
    assert theirs.retention_status == "ACTIVE"


def test_archive_idle_sessions_is_user_scoped(db):
    user = get_or_create_demo_user(db)
    other = _second_user(db)
    idle_mine = _idle_session(db, user.user_id, days_idle=3)
    idle_theirs = _idle_session(db, other.user_id, days_idle=3)
    atom_mine = _atom(db, user.user_id, mtype="EVENT", priority="HIGH",
                      valid_from=NOW - timedelta(days=3),
                      session_id=idle_mine.session_id, attribute="idle_mine")
    atom_theirs = _atom(db, other.user_id, mtype="EVENT", priority="HIGH",
                        valid_from=NOW - timedelta(days=3),
                        session_id=idle_theirs.session_id, attribute="idle_theirs")

    archived = archive_idle_sessions(db, now=NOW, idle_hours=24,
                                     user_id=user.user_id)
    assert atom_mine.memory_id in [a.memory_id for a in archived]
    assert atom_mine.retention_status == "ARCHIVED"
    assert atom_theirs.memory_id not in [a.memory_id for a in archived]
    assert atom_theirs.retention_status == "ACTIVE"


def test_reactivate_resumes_idle_archived_atoms(db):
    user = get_or_create_demo_user(db)
    idle = _idle_session(db, user.user_id, days_idle=3)
    atom = _atom(db, user.user_id, mtype="EVENT", priority="HIGH",
                 valid_from=NOW - timedelta(days=3), session_id=idle.session_id)
    archive_idle_sessions(db, now=NOW, idle_hours=24)
    db.flush()
    assert atom.retention_status == "ARCHIVED"

    reactivated = reactivate_session_atoms(db, idle.session_id)
    assert atom.memory_id in [a.memory_id for a in reactivated]
    assert atom.retention_status == "ACTIVE"
    assert atom.is_active is True


def test_reactivate_ignores_expiry_archives(db):
    user = get_or_create_demo_user(db)
    idle = _idle_session(db, user.user_id, days_idle=3)
    expired = _atom(db, user.user_id, mtype="EVENT", priority="HIGH",
                    valid_from=NOW - timedelta(days=3),
                    session_id=idle.session_id, value="expired one")
    expired.retention_status = "ARCHIVED"
    expired.is_active = False
    db.add(RetentionLog(
        memory_id=expired.memory_id,
        action="ARCHIVE",
        reason="expired on 2026-01-01 per user request",
        score=0.0,
    ))
    db.flush()

    reactivated = reactivate_session_atoms(db, idle.session_id)
    assert reactivated == []
    assert expired.retention_status == "ARCHIVED"


def test_locomo_sessions_archive_after_two_days(db):
    user = get_or_create_demo_user(db)
    locomo = _idle_session(db, user.user_id, days_idle=3, title="LoCoMo conv-26 · Session 1")
    aarav_fresh = _idle_session(db, user.user_id, days_idle=3, title="Onboarding chat")
    l_atom = _atom(db, user.user_id, mtype="EVENT", priority="HIGH",
                   valid_from=NOW - timedelta(days=3), session_id=locomo.session_id,
                   attribute="pref", value="lo como one")
    o_atom = _atom(db, user.user_id, mtype="EVENT", priority="HIGH",
                   valid_from=NOW - timedelta(days=3), session_id=aarav_fresh.session_id,
                   attribute="seat", value="window")

    archived = archive_idle_sessions(db, now=NOW)

    assert l_atom.memory_id in [a.memory_id for a in archived], "LoCoMo idle 3d > 48h"
    assert o_atom.memory_id not in [a.memory_id for a in archived], "Aarav idle 3d < 1 week"
    assert o_atom.retention_status == "ACTIVE"
    log_rows = db.scalars(select(RetentionLog)).all()
    assert any(l.memory_id == l_atom.memory_id and "48 hours" in l.reason for l in log_rows)

def test_idle_fact_remains_available_across_sessions(db):
    user = get_or_create_demo_user(db)
    session = _idle_session(db, user.user_id, days_idle=10)
    fact = _atom(db, user.user_id, mtype="FACT", priority="MEDIUM",
                 valid_from=NOW, session_id=session.session_id)
    archive_idle_sessions(db, now=NOW)
    assert fact.is_active


def test_legacy_idle_repair_skips_newer_and_expired_facts(db):
    from app.services.retention import restore_legacy_idle_facts
    user = get_or_create_demo_user(db)
    def old(key):
        row = _atom(db,user.user_id,mtype="FACT",priority="HIGH",valid_from=NOW-timedelta(days=3),attribute=key)
        row.is_active = False
        row.retention_status = "ARCHIVED"
        db.add(RetentionLog(memory_id=row.memory_id,action="ARCHIVE",reason="session idle for > 48 hours",score=0))
        db.flush()
        return row
    valid = old("name")
    old("job")
    old("expired").expires_at = NOW-timedelta(hours=1)
    _atom(db,user.user_id,mtype="FACT",priority="HIGH",valid_from=NOW,attribute="job")
    assert [a.memory_id for a in restore_legacy_idle_facts(db)] == [valid.memory_id]
    assert restore_legacy_idle_facts(db) == []


def test_stale_unused_months_old_rule_keeps_essential_atoms(db):
    user = get_or_create_demo_user(db)
    ninety_days_ago = NOW - timedelta(days=90)
    old_unused = _atom(
        db, user.user_id, mtype="FACT", priority="MEDIUM",
        valid_from=ninety_days_ago, attribute="old_snack",
    )
    old_unused.updated_at = ninety_days_ago
    old_frequent = _atom(
        db, user.user_id, mtype="FACT", priority="MEDIUM",
        valid_from=ninety_days_ago, attribute="name",
    )
    old_frequent.updated_at = ninety_days_ago
    old_frequent.access_count = 2
    old_high_used = _atom(
        db, user.user_id, mtype="FACT", priority="HIGH",
        valid_from=ninety_days_ago, attribute="role",
    )
    old_high_used.updated_at = ninety_days_ago
    old_high_used.access_count = 1
    db.flush()

    mgr = RetentionManager(db, stale_unused_days=60)
    assert mgr.decision(old_unused, NOW)[0] == "ARCHIVE"
    assert mgr.decision(old_frequent, NOW)[0] == "KEEP"
    assert mgr.decision(old_high_used, NOW)[0] == "KEEP"


def test_purge_expired_archives_respects_grace_period_and_exemptions(db):
    from app.services.retention import purge_expired_archives

    user = get_or_create_demo_user(db)
    old_archived = _atom(
        db, user.user_id, mtype="FACT", priority="MEDIUM",
        valid_from=NOW - timedelta(days=90), attribute="purge_me",
    )
    old_archived.is_active = False
    old_archived.retention_status = "ARCHIVED"
    old_archived.valid_until = NOW - timedelta(days=35)

    recent_archived = _atom(
        db, user.user_id, mtype="FACT", priority="MEDIUM",
        valid_from=NOW - timedelta(days=90), attribute="keep_grace",
    )
    recent_archived.is_active = False
    recent_archived.retention_status = "ARCHIVED"
    recent_archived.valid_until = NOW - timedelta(days=10)

    pinned_archived = _atom(
        db, user.user_id, mtype="FACT", priority="MEDIUM",
        valid_from=NOW - timedelta(days=90), attribute="keep_pinned",
    )
    pinned_archived.is_active = False
    pinned_archived.retention_status = "ARCHIVED"
    pinned_archived.is_pinned = True
    pinned_archived.valid_until = NOW - timedelta(days=45)
    db.flush()

    purged = purge_expired_archives(db, grace_days=30, now=NOW, allow_when_disabled=True)
    assert purged == [old_archived.memory_id]
    assert db.get(MemoryAtom, old_archived.memory_id) is None
    assert db.get(MemoryAtom, recent_archived.memory_id) is not None
    assert db.get(MemoryAtom, pinned_archived.memory_id) is not None


def _old_archived(db, user_id, attribute, *, valid_until_days=35,
                  archived_at_days=None):
    atom = _atom(db, user_id, mtype="FACT", priority="MEDIUM",
                 valid_from=NOW - timedelta(days=90), attribute=attribute)
    atom.is_active = False
    atom.retention_status = "ARCHIVED"
    atom.valid_until = NOW - timedelta(days=valid_until_days)
    if archived_at_days is not None:
        atom.archived_at = NOW - timedelta(days=archived_at_days)
    db.flush()
    return atom


def test_purge_expired_archives_is_user_scoped(db):
    """A request-scoped purge must never delete another user's memories."""
    import uuid

    from app.models import User
    from app.services.retention import purge_expired_archives

    user = get_or_create_demo_user(db)
    other = User(user_id=uuid.uuid4(), name="Other User")
    db.add(other)
    db.flush()
    mine = _old_archived(db, user.user_id, "mine")
    theirs = _old_archived(db, other.user_id, "theirs")

    purged = purge_expired_archives(db, grace_days=30, now=NOW,
                                    user_id=user.user_id, allow_when_disabled=True)
    assert purged == [mine.memory_id]
    assert db.get(MemoryAtom, mine.memory_id) is None
    assert db.get(MemoryAtom, theirs.memory_id) is not None

    # The unscoped maintenance path still cleans up everyone.
    assert purge_expired_archives(db, grace_days=30, now=NOW,
                                  allow_when_disabled=True) == [theirs.memory_id]


def test_restore_eligibility_only_allows_archived_and_unexpired(db):
    from app.services.retention import restore_eligibility

    user = get_or_create_demo_user(db)
    archived = _old_archived(db, user.user_id, "restorable")
    assert restore_eligibility(archived, NOW) is None

    superseded = _atom(db, user.user_id, mtype="FACT", priority="MEDIUM",
                       valid_from=NOW - timedelta(days=10), attribute="superseded")
    superseded.is_active = False
    superseded.valid_until = NOW - timedelta(days=1)
    assert "superseded or withdrawn" in restore_eligibility(superseded, NOW)

    expired = _old_archived(db, user.user_id, "expired")
    expired.expires_at = NOW - timedelta(days=1)
    assert "expired" in restore_eligibility(expired, NOW)

    future = _old_archived(db, user.user_id, "future_expiry")
    future.expires_at = NOW + timedelta(days=1)
    assert restore_eligibility(future, NOW) is None


def test_purge_is_disabled_by_default(db, monkeypatch):
    from app.config import settings
    from app.services.retention import purge_expired_archives

    user = get_or_create_demo_user(db)
    old = _old_archived(db, user.user_id, "purge_disabled")
    monkeypatch.setattr(settings, "retention_purge_enabled", False)

    assert purge_expired_archives(db, grace_days=30, now=NOW) == []
    assert db.get(MemoryAtom, old.memory_id) is not None

    assert purge_expired_archives(db, grace_days=30, now=NOW,
                                  allow_when_disabled=True) == [old.memory_id]


def test_purge_measures_grace_from_archived_at(db):
    from app.services.retention import purge_expired_archives

    user = get_or_create_demo_user(db)
    # Fact history is old, but it was archived only two days ago.
    recently_archived = _old_archived(db, user.user_id, "recent_archive",
                                     valid_until_days=90, archived_at_days=2)
    # Fact history is recent, but it has been archived for 45 days.
    long_archived = _old_archived(db, user.user_id, "long_archive",
                                 valid_until_days=1, archived_at_days=45)

    purged = purge_expired_archives(db, grace_days=30, now=NOW,
                                    allow_when_disabled=True)
    assert purged == [long_archived.memory_id]
    assert db.get(MemoryAtom, recently_archived.memory_id) is not None
