from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .models import published_at_from_note_id
from .store import Store


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def assign_tiers(store: Store, blogger_ids: list[str], now: datetime) -> dict[str, str]:
    """按近 30 天发帖数把博主分成 high/low，前 60% 为 high；无数据者归 high。"""
    counts: dict[str, int] = {}
    cutoff = now - timedelta(days=30)
    with sqlite3.connect(store.db_path) as conn:
        for uid in blogger_ids:
            ids = [
                row[0]
                for row in conn.execute(
                    "SELECT note_id FROM notes WHERE blogger_user_id = ?", (uid,)
                ).fetchall()
            ]
            counts[uid] = sum(
                1 for nid in ids
                if (dt := published_at_from_note_id(nid)) is not None and dt >= cutoff
            )

    ranked = sorted(blogger_ids, key=lambda uid: (-counts[uid], uid))
    high_count = -(-len(ranked) * 6 // 10)  # ceil(60%)
    high_ids = set(ranked[:high_count])
    tiers = {}
    for uid in blogger_ids:
        if counts[uid] == 0:
            tiers[uid] = "high"
        else:
            tiers[uid] = "high" if uid in high_ids else "low"
    return tiers


def should_skip(blogger_id: str, tier: str, round_index: int, low_every: int) -> bool:
    """高频从不跳过；低频每 low_every 轮扫一次，用稳定哈希分散到不同轮次。"""
    if tier != "low" or low_every <= 1:
        return False
    slot = hashlib.md5(blogger_id.encode()).digest()[0] % low_every
    return round_index % low_every != slot


class Backoff:
    """失败退避状态；只存在内存中，重启清零。"""

    def __init__(self) -> None:
        self.failures: dict[str, int] = {}
        self.failed_at: dict[str, datetime] = {}
        self.global_failures = 0

    def record_failure(self, blogger_id: str) -> None:
        self.failures[blogger_id] = self.failures.get(blogger_id, 0) + 1
        self.failed_at[blogger_id] = _utcnow()

    def record_success(self, blogger_id: str) -> None:
        self.failures.pop(blogger_id, None)
        self.failed_at.pop(blogger_id, None)

    def skip_until(self, blogger_id: str, now: datetime) -> datetime | None:
        n = self.failures.get(blogger_id, 0)
        if n < 2:
            return None
        duration = min(2 ** (n - 1) * 30, 30 * 60)
        deadline = self.failed_at[blogger_id] + timedelta(seconds=duration)
        return deadline if now < deadline else None

    def record_global_failure(self) -> None:
        self.global_failures += 1

    def record_global_success(self) -> None:
        self.global_failures = 0

    def global_pause(self, base_seconds: float) -> float:
        return min(base_seconds * (2 ** self.global_failures - 1), 4 * 3600)


@dataclass
class Pacing:
    tiers: dict[str, str]
    round_index: int = 0
    backoff: Backoff = field(default_factory=Backoff)
    skipped: set[str] = field(default_factory=set)
    tiers_updated_at: datetime | None = None
