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
    assert sum(len(s) for s in skipped) == len(ids)
    assert all(sum(b in s for s in skipped) == 1 for b in ids)


def test_high_tier_never_skipped():
    assert all(not should_skip("any", "high", r, 3) for r in range(10))
