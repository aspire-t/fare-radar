import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.notifier import WebhookNotifier
from fare_radar.store import Store
from fare_radar.watcher import run_once


@pytest.fixture
def settings():
    return Settings(
        bloggers=[Blogger("XIAOYANYA115", "4304988717", "博主A", "tok")],
        interval_seconds=1800,
        webhook_platform="wecom",
        webhook_url="https://h",
        webhook_secret=None,
        db_path=None,
    )


@pytest.fixture
def fake_source():
    class Source:
        notes = []

        def check_login(self):
            return True

        def list_notes(self, blogger):
            return list(self.notes)

        def refresh_token(self, blogger):
            return None

    return Source()


@pytest.fixture
def login_failing_source():
    class Source:
        def check_login(self):
            return False

        def list_notes(self, blogger):
            raise AssertionError("should not be called")

        def refresh_token(self, blogger):
            return None

    return Source()


@pytest.fixture
def fake_store(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    return store


@pytest.fixture
def notifier():
    messages = []
    n = WebhookNotifier("wecom", "https://h", None, lambda u, p: messages.append(p))
    n.messages = messages
    return n


@pytest.fixture
def failing_notifier():
    class Failing:
        def send(self, title, lines):
            raise RuntimeError("webhook down")

    return Failing()


def test_first_sighting_is_baseline_only(fake_source, fake_store, notifier, settings):
    fake_source.notes = [Note("n1", "4304988717", "杭州往返东京1k8", "tok")]
    result = run_once(settings, fake_source, fake_store, notifier, sleep=lambda _: None)
    assert result.new_count == 0 and notifier.messages == []


def test_send_failure_is_retried(fake_source, fake_store, failing_notifier, settings):
    fake_store.mark_blogger_seen("4304988717", [])
    fake_source.notes = [Note("n1", "4304988717", "杭州往返东京1k8", "tok")]
    run_once(settings, fake_source, fake_store, failing_notifier, sleep=lambda _: None)
    assert fake_store.find_new_notes("4304988717", [Note("n1", "4304988717", "杭州往返东京1k8", "tok")])


def test_login_failure_alerts_and_skips_round(login_failing_source, fake_store, notifier, settings):
    result = run_once(settings, login_failing_source, fake_store, notifier, sleep=lambda _: None)
    assert result.alerted and result.new_count == 0


def test_notification_uses_blogger_name(fake_source, fake_store, notifier, settings):
    fake_store.mark_blogger_seen("4304988717", [])
    fake_source.notes = [Note("n1", "4304988717", "杭州往返东京1k8", "t1")]
    run_once(settings, fake_source, fake_store, notifier, sleep=lambda _: None)
    content = notifier.messages[0]["markdown"]["content"]
    assert "博主A" in content and "[杭州往返东京1k8]" in content and "xsec_token=t1" in content


def _ts_note(dt, title, token="t"):
    from zoneinfo import ZoneInfo

    note_id = f"{int(dt.timestamp()):08x}" + "0" * 16
    return Note(note_id, "4304988717", title, token)


def test_backfill_old_notes_not_pushed(fake_source, fake_store, notifier, settings):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Asia/Shanghai")
    baseline = _ts_note(datetime(2026, 12, 1, tzinfo=tz), "杭州往返东京1k8")
    fake_store.mark_blogger_seen("4304988717", [baseline])

    old = _ts_note(datetime(2026, 7, 1, tzinfo=tz), "上海往返东京 旧帖 1k8")
    new = _ts_note(datetime(2026, 12, 5, tzinfo=tz), "上海往返东京 新帖 1k8")
    fake_source.notes = [baseline, old, new]

    result = run_once(settings, fake_source, fake_store, notifier, sleep=lambda _: None)

    assert result.new_count == 1
    content = notifier.messages[0]["markdown"]["content"]
    assert "新帖" in content and "旧帖" not in content
    assert fake_store.find_new_notes("4304988717", [old]) == []
