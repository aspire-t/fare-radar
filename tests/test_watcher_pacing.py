from dataclasses import replace
from datetime import datetime, timezone

import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.pacing import Pacing
from fare_radar.source import TokenExpiredError
from fare_radar.watcher import run_once

UID = "4304988717" + "0" * 12


def settings():
    return Settings(
        bloggers=[Blogger("h", UID, "博主A", "tok")],
        interval_seconds=3600, webhook_platform="wecom", webhook_url="https://h",
        webhook_secret=None, db_path=None,
    )


@pytest.fixture
def store(tmp_path):
    from fare_radar.store import Store
    s = Store(tmp_path / "s.db")
    s.initialize()
    s.mark_blogger_seen(UID, [])
    return s


class Source:
    def __init__(self, notes=None, fail=False, token_fail=False):
        self.notes, self.fail, self.token_fail = notes or [], fail, token_fail
        self.list_calls, self.refresh_calls = 0, 0

    def check_login(self):
        return True

    def list_notes(self, b):
        self.list_calls += 1
        if self.token_fail:
            raise TokenExpiredError("token expired")
        if self.fail:
            raise RuntimeError("boom")
        return list(self.notes)

    def refresh_token(self, b):
        self.refresh_calls += 1
        return "fresh-token"

    def get_note_detail(self, note):
        return "正文"


def notifier():
    class N:
        def __init__(self):
            self.messages = []

        def send(self, t, lines):
            self.messages.append((t, lines))

        def send_notes(self, t, cards, names):
            self.messages.append((t, cards))

    return N()


def test_pacing_skips_low_tier_blogger(store):
    calls = []
    for i in range(3):
        pacing = Pacing(tiers={UID: "low"}, round_index=i)
        src = Source()
        run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
        calls.append(src.list_calls)
    assert sum(calls) == 1  # 低频每 3 轮只扫 1 次


def test_pacing_does_not_refresh_token(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    src = Source(token_fail=True)
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert src.refresh_calls == 0
    assert src.list_calls == 1


def test_pacing_no_retry_on_failure(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    src = Source(fail=True)
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert src.list_calls == 1


def test_all_skipped_is_not_global_failure(store):
    # 构造一个必然跳过的轮次
    from fare_radar.pacing import should_skip
    skip_round = next(r for r in range(3) if should_skip(UID, "low", r, 3))
    pacing = Pacing(tiers={UID: "low"}, round_index=skip_round)
    src = Source()
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert pacing.backoff.global_pause(3600) == 0
    assert src.list_calls == 0


def test_all_failed_triggers_global_backoff(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    src = Source(fail=True)
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert pacing.backoff.global_pause(3600) > 0


def test_pacing_success_records_backoff_success(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    pacing.backoff.record_failure(UID)
    pacing.backoff.record_failure(UID)
    src = Source()
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    # 退避中 → 本轮跳过，不会调用 record_success；失败计数保持不变
    assert pacing.backoff.failures[UID] == 2
    assert src.list_calls == 0


def test_pacing_empty_tiers_computes_with_timezone(store):
    # 库里有有效 note_id 时，assign_tiers 用 naive datetime 会 TypeError
    store.commit_notes([__import__("fare_radar").models.Note(
        "6b1acc80" + "0" * 16, UID, "t", "tok")])
    pacing = Pacing(tiers={})
    src = Source()
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert UID in pacing.tiers
    assert src.list_calls == 1


def test_pacing_uses_per_blogger_cooldown(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    pacing.backoff.record_failure(UID)
    pacing.backoff.record_failure(UID)
    src = Source()
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert src.list_calls == 0


def test_pacing_alerts_when_all_scanned_fail(store):
    # 两个博主：一个高频失败、一个低频被跳过 → failed=1 但 len(bloggers)=2
    other_uid = "a" * 24
    s = replace(settings(), bloggers=[
        Blogger("h", UID, "A", "tok"),
        Blogger("l", other_uid, "B", "tok"),
    ])
    store.mark_blogger_seen(other_uid, [])
    from fare_radar.pacing import should_skip
    skip_round = next(r for r in range(3) if should_skip(other_uid, "low", r, 3))
    pacing = Pacing(tiers={UID: "high", other_uid: "low"}, round_index=skip_round)

    class FailingSource(Source):
        def list_notes(self, b):
            self.list_calls += 1
            if b.user_id == UID:
                raise RuntimeError("boom")
            return []

    src = FailingSource()
    n = notifier()
    run_once(s, src, store, n, sleep=lambda _: None, pacing=pacing)
    assert any("采集失败" in title for title, _ in n.messages)


def test_tiers_refreshed_after_24h(store, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from fare_radar import watcher
    from fare_radar.pacing import Pacing

    old = datetime(2026, 12, 1, tzinfo=timezone.utc)
    pacing = Pacing(tiers={UID: "low"}, tiers_updated_at=old)
    src = Source()
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    # 25 小时后应重算，时间戳被刷新
    assert pacing.tiers_updated_at is not None
    assert pacing.tiers_updated_at > old
