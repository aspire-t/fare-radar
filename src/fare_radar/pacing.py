from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from .models import published_at_from_note_id
from .store import Store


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
    return round_index % low_every == hash(blogger_id) % low_every
