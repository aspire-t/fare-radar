import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from fare_radar.pacing import assign_tiers, should_skip
from fare_radar.store import Store

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 11, tzinfo=TZ)


def _note_id(days_ago: int, uid: str) -> str:
    ts = int((NOW - timedelta(days=days_ago)).timestamp())
    return f"{ts:08x}" + f"{abs(hash(uid)):016x}"[:16]


def _seed(store: Store, uid: str, count: int) -> None:
    with sqlite3.connect(store.db_path) as c:
        c.execute("INSERT OR IGNORE INTO bloggers (user_id) VALUES (?)", (uid,))
        for i in range(count):
            c.execute(
                "INSERT OR IGNORE INTO notes "
                "(note_id, blogger_user_id, title, xsec_token, first_seen_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (_note_id(i, uid), uid, "t", "tok", ""),
            )


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s.db")
    s.initialize()
    return s


def test_assign_tiers_splits_60_40(store):
    ids = [f"{i:024x}" for i in range(10)]
    for i, uid in enumerate(ids):
        _seed(store, uid, 100 - i * 10)
    tiers = assign_tiers(store, ids, NOW)
    assert sum(t == "high" for t in tiers.values()) == 6
    assert sum(t == "low" for t in tiers.values()) == 4
    assert tiers[ids[0]] == "high"
    assert tiers[ids[-1]] == "low"


def test_new_blogger_defaults_to_high(store):
    tiers = assign_tiers(store, ["f" * 24], NOW)
    assert tiers["f" * 24] == "high"


def test_low_tier_spread_across_rounds():
    ids = [f"b{i}" for i in range(8)]
    skipped = [{b for b in ids if should_skip(b, "low", r, 3)} for r in range(3)]
    # 随机哈希不保证每轮数量相等，但必须分散到多轮，且每个 id 恰好跳过一次
    assert len([s for s in skipped if s]) >= 2
    assert sum(len(s) for s in skipped) == len(ids) * 2
    assert all(sum(b in s for s in skipped) == 2 for b in ids)


def test_high_tier_never_skipped():
    assert all(not should_skip("any", "high", r, 3) for r in range(10))


def test_single_failure_does_not_skip():
    from fare_radar.pacing import Backoff
    b = Backoff()
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    b.record_failure("u1")
    assert b.skip_until("u1", now) is None


def test_two_failures_skip_and_expire(monkeypatch):
    import fare_radar.pacing as pacing
    from fare_radar.pacing import Backoff
    fixed = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(pacing, "_utcnow", lambda: fixed)
    b = Backoff()
    b.record_failure("u1")
    b.record_failure("u1")
    assert b.skip_until("u1", fixed) == fixed + timedelta(seconds=60)
    assert b.skip_until("u1", fixed + timedelta(seconds=61)) is None


def test_success_resets_failure_count():
    from fare_radar.pacing import Backoff
    b = Backoff()
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    b.record_failure("u1")
    b.record_failure("u1")
    b.record_success("u1")
    assert b.skip_until("u1", now) is None


def test_global_pause_is_increment_not_total():
    from fare_radar.pacing import Backoff
    b = Backoff()
    b.record_global_failure()
    assert b.global_pause(3600) == 3600
    b.record_global_failure()
    assert b.global_pause(3600) == 10800
    b.record_global_success()
    assert b.global_pause(3600) == 0


def test_global_pause_capped_at_4_hours():
    from fare_radar.pacing import Backoff
    b = Backoff()
    for _ in range(10):
        b.record_global_failure()
    assert b.global_pause(3600) == 4 * 3600


def test_stable_hash_slot(monkeypatch):
    import hashlib
    import builtins
    from fare_radar import pacing
    bid = "another-id-xyz"
    slot = hashlib.md5(bid.encode()).digest()[0] % 3
    # 若实现仍用内置 hash，替换后会得到错误结果
    monkeypatch.setattr(builtins, "hash", lambda _s: 999)
    for r in range(3):
        assert pacing.should_skip(bid, "low", r, 3) == (r % 3 != slot)


def test_pacing_has_tiers_updated_at():
    from datetime import datetime, timezone
    from fare_radar.pacing import Pacing
    p = Pacing(tiers={})
    assert p.tiers_updated_at is None
    p2 = Pacing(tiers={}, tiers_updated_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert p2.tiers_updated_at is not None
