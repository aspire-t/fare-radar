import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.source import McpUnavailableError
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
        self.messages.append(title)

    def send_notes(self, title, notes, names):
        pass


class UnavailableSource:
    def check_login(self):
        raise McpUnavailableError("connection reset")


class BrokenLoginSource:
    def check_login(self):
        raise RuntimeError("boom")


class LoggedOutSource:
    def check_login(self):
        return False


def test_mcp_unavailable_no_login_alert(store):
    n = Notifier()
    run_once(settings(), UnavailableSource(), store, n, sleep=lambda _: None)
    assert not any("登录失效" in t for t in n.messages)


def test_login_alert_deduped(store):
    n = Notifier()
    s = LoggedOutSource()
    run_once(settings(), s, store, n, sleep=lambda _: None)
    run_once(settings(), s, store, n, sleep=lambda _: None)
    assert sum("登录失效" in t for t in n.messages) == 1


def test_mcp_unavailable_alert_deduped(store):
    n = Notifier()
    src = UnavailableSource()
    for _ in range(2):
        run_once(settings(), src, store, n, sleep=lambda _: None)
    assert sum("采集失败" in t for t in n.messages) == 1
