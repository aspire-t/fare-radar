from dataclasses import replace

import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.watcher import run_once

UID = "4304988717" + "0" * 12


def settings(highlight=()):
    s = Settings(
        bloggers=[Blogger("h", UID, "博主A", "tok")],
        interval_seconds=3600, webhook_platform="wecom", webhook_url="https://h",
        webhook_secret=None, db_path=None,
    )
    return replace(s, highlight_travel=highlight)


def notes():
    # 时间顺序：五一最旧，普通居中，国庆最新
    return [
        Note("609a42f4" + "0" * 16, UID, "27年正五一上海往返美国4299", "t"),
        Note("60a00000" + "0" * 16, UID, "上海往返日本2600", "t"),
        Note("60b00000" + "0" * 16, UID, "27年国庆意大利4400", "t"),
    ]


class Source:
    def __init__(self, items):
        self.items = items

    def check_login(self):
        return True

    def list_notes(self, b):
        return list(self.items)

    def refresh_token(self, b):
        return None

    def get_note_detail(self, note):
        return "正文"


@pytest.fixture
def store(tmp_path):
    from fare_radar.store import Store
    s = Store(tmp_path / "s.db")
    s.initialize()
    s.mark_blogger_seen(UID, [])
    return s


def _pushed_titles(store, cfg):
    pushed = []

    class N:
        def send(self, t, lines):
            pass

        def send_notes(self, t, notes, names):
            pushed.extend(n.title for n in notes)

    run_once(cfg, Source(notes()), store, N(), sleep=lambda _: None)
    return pushed


def test_highlight_sorts_matching_notes_first(store):
    assert _pushed_titles(store, settings(("2027-五一",))) == [
        "27年正五一上海往返美国4299", "上海往返日本2600", "27年国庆意大利4400",
    ]


def test_multiple_highlights_keep_relative_order(store):
    assert _pushed_titles(store, settings(("2027-五一", "2027-国庆"))) == [
        "27年正五一上海往返美国4299", "27年国庆意大利4400", "上海往返日本2600",
    ]


def test_no_highlight_keeps_original_order(store):
    assert _pushed_titles(store, settings()) == [
        "27年正五一上海往返美国4299", "上海往返日本2600", "27年国庆意大利4400",
    ]
