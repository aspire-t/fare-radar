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


def _run(tmp_path, settings, titles):
    store = Store(tmp_path / "s.db")
    store.initialize()
    store.mark_blogger_seen("6123689e000000000100930d", [])
    notes = [Note(f"n{i}", "6123689e000000000100930d", t, f"t{i}") for i, t in enumerate(titles)]

    class Source:
        def check_login(self):
            return True

        def list_notes(self, blogger):
            return notes

        def refresh_token(self, blogger):
            return None

    notifier = RecordingNotifier()
    result = run_once(settings, Source(), store, notifier, sleep=lambda _: None)
    return notifier, result, store


def test_scope_match_is_pushed_without_flight_keyword(tmp_path, settings):
    # 无「机票/往返/价格」等词，只命中节假日，也要推
    notifier, result, _ = _run(tmp_path, settings, ["27年五一/国庆墨尔本"])
    assert notifier.calls[0][2] == ["27年五一/国庆墨尔本"]
    assert result.new_count == 1


def test_out_of_scope_is_not_pushed(tmp_path, settings):
    # 既无地区也无关假日，不推
    notifier, result, _ = _run(tmp_path, settings, ["从金字塔到红海穿越时空"])
    assert notifier.calls == []
    assert result.new_count == 0


def test_region_only_is_pushed(tmp_path, settings):
    notifier, result, _ = _run(tmp_path, settings, ["上海出发 曼谷1k2"])
    assert notifier.calls[0][2] == ["上海出发 曼谷1k2"]


def test_non_scope_notes_still_persisted(tmp_path, settings):
    _, _, store = _run(tmp_path, settings, ["从金字塔到红海"])
    known = store.find_new_notes("6123689e000000000100930d", [Note("n0", "", "", "")])
    assert known == []
