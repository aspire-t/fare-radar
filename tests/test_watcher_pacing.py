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
    assert sum(calls) == 2  # 3 轮里恰好 1 轮跳过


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
    # 构造一个必然跳过的轮次：找到 hash(UID)%3 的轮次
    skip_round = hash(UID) % 3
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
    assert pacing.backoff.skip_until(UID, datetime(2026, 12, 11, tzinfo=timezone.utc)) is None
