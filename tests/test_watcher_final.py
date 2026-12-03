import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.notifier import WebhookNotifier
from fare_radar.source import LoginExpiredError, TokenExpiredError
from fare_radar.store import Store
from fare_radar.watcher import run_once


@pytest.fixture
def settings():
    return Settings(
        bloggers=[Blogger("h", "6123689e000000000100930d", "博主A", "tok")],
        interval_seconds=1800,
        webhook_platform="wecom",
        webhook_url="https://h",
        webhook_secret=None,
        db_path=None,
    )


@pytest.fixture
def notifier():
    messages = []
    n = WebhookNotifier("wecom", "https://h", None, lambda u, p: messages.append(p))
    n.messages = messages
    return n


def test_login_error_after_token_refresh_alerts(tmp_path, settings, notifier):
    store = Store(tmp_path / "s.db")
    store.initialize()

    class Source:
        def check_login(self):
            return True

        def list_notes(self, blogger):
            raise TokenExpiredError("expired")

        def refresh_token(self, blogger):
            raise LoginExpiredError("not logged in")

    result = run_once(settings, Source(), store, notifier, sleep=lambda _: None)
    assert result.alerted and result.new_count == 0
    assert any("登录失效" in str(m) for m in notifier.messages)


def test_login_error_during_retry_alerts(tmp_path, settings, notifier):
    store = Store(tmp_path / "s.db")
    store.initialize()

    class Source:
        def check_login(self):
            return True

        def list_notes(self, blogger):
            if blogger.xsec_token == "tok":
                raise TokenExpiredError("expired")
            raise LoginExpiredError("not logged in")

        def refresh_token(self, blogger):
            return "fresh"

    result = run_once(settings, Source(), store, notifier, sleep=lambda _: None)
    assert result.alerted and result.new_count == 0
    assert any("登录失效" in str(m) for m in notifier.messages)


def test_all_bloggers_fail_alerts(tmp_path, settings, notifier):
    store = Store(tmp_path / "s.db")
    store.initialize()

    class Source:
        def check_login(self):
            return True

        def list_notes(self, blogger):
            raise RuntimeError("boom")

        def refresh_token(self, blogger):
            return None

    result = run_once(settings, Source(), store, notifier, sleep=lambda _: None)
    assert result.alerted
    assert any("失败" in str(m) for m in notifier.messages)
