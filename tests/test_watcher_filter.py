import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.store import Store
from fare_radar.watcher import run_once


class RecordingNotifier:
    def __init__(self):
        self.calls = []

    def send(self, title, lines):
        self.calls.append(("text", title, lines))

    def send_notes(self, title, notes, names):
        self.calls.append(("notes", title, [n.title for n in notes]))


@pytest.fixture
def settings():
    return Settings(
        bloggers=[Blogger("h", "6123689e000000000100930d", "博主A", "tok")],
        interval_seconds=1800,
        webhook_platform="feishu",
        webhook_url="https://h",
        webhook_secret=None,
        db_path=None,
    )


def test_only_flight_notes_are_pushed(tmp_path, settings):
    store = Store(tmp_path / "s.db")
    store.initialize()
    store.mark_blogger_seen("6123689e000000000100930d", [])

    class Source:
        def check_login(self):
            return True

        def list_notes(self, blogger):
            return [
                Note("n1", "6123689e000000000100930d", "上海往返东京1k8", "t1"),
                Note("n2", "6123689e000000000100930d", "从金字塔到红海穿越时空", "t2"),
            ]

        def refresh_token(self, blogger):
            return None

    notifier = RecordingNotifier()
    result = run_once(settings, Source(), store, notifier, sleep=lambda _: None)

    kind, title, titles = notifier.calls[0]
    assert kind == "notes"
    assert titles == ["上海往返东京1k8"]
    assert result.new_count == 1


def test_non_flight_notes_still_persisted(tmp_path, settings):
    store = Store(tmp_path / "s.db")
    store.initialize()
    store.mark_blogger_seen("6123689e000000000100930d", [])

    class Source:
        def check_login(self):
            return True

        def list_notes(self, blogger):
            return [Note("n2", "6123689e000000000100930d", "从金字塔到红海", "t2")]

        def refresh_token(self, blogger):
            return None

    notifier = RecordingNotifier()
    run_once(settings, Source(), store, notifier, sleep=lambda _: None)

    assert notifier.calls == []
    known = store.find_new_notes("6123689e000000000100930d", [Note("n2", "", "", "")])
    assert known == []
