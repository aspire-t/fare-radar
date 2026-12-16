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


class Notifier:
    def __init__(self):
        self.messages = []

    def send(self, title, lines):
        self.messages.append((title, lines))

    def send_notes(self, title, notes, names):
        pass


class TokenExpiredSource:
    def __init__(self):
        self.refresh_calls = 0

    def check_login(self):
        return True

    def list_notes(self, b):
        raise TokenExpiredError("xsec_token expired")

    def refresh_token(self, b):
        self.refresh_calls += 1
        return None

    def get_note_detail(self, note):
        return ""


def test_pacing_token_expiry_alerts(store):
    n = Notifier()
    pacing = Pacing(tiers={UID: "high"})
    src = TokenExpiredSource()
    run_once(settings(), src, store, n, sleep=lambda _: None, pacing=pacing)
    assert any("token" in t for t, _ in n.messages)
    assert src.refresh_calls == 0  # pacing 模式不补拉 search_feeds


def test_pacing_token_expiry_not_counted_as_failure(store):
    n = Notifier()
    pacing = Pacing(tiers={UID: "high"})
    run_once(settings(), TokenExpiredSource(), store, n, sleep=lambda _: None, pacing=pacing)
    assert pacing.backoff.failures.get(UID, 0) == 0
    assert pacing.backoff.global_pause(3600) == 0


def test_token_alert_deduped(store):
    n = Notifier()
    src = TokenExpiredSource()
    for _ in range(2):
        run_once(settings(), src, store, n, sleep=lambda _: None,
                 pacing=Pacing(tiers={UID: "high"}))
    assert sum("token" in t for t, _ in n.messages) == 1
