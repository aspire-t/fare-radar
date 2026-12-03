import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.store import Store
from fare_radar.watcher import run_once


class Rec:
    def __init__(self):
        self.titles = []

    def send(self, title, lines):
        self.titles.append(title)

    def send_notes(self, title, notes, names):
        self.titles.append(title)


def _settings():
    return Settings(
        bloggers=[Blogger("h", "6123689e000000000100930d", "博主A", "tok")],
        interval_seconds=1800,
        webhook_platform="feishu",
        webhook_url="",
        webhook_secret=None,
        db_path=None,
    )


def test_push_title_uses_new_brand(tmp_path):
    store = Store(tmp_path / "s.db")
    store.initialize()
    store.mark_blogger_seen("6123689e000000000100930d", [])

    class Src:
        def check_login(self):
            return True

        def list_notes(self, b):
            return [Note("n1", "6123689e000000000100930d", "上海正五一往返东京1k8", "t")]

        def refresh_token(self, b):
            return None

    rec = Rec()
    run_once(_settings(), Src(), store, rec, sleep=lambda _: None)
    assert rec.titles[0].startswith("机票助手 发现")


def test_login_alert_uses_new_brand(tmp_path):
    store = Store(tmp_path / "s.db")
    store.initialize()

    class Src:
        def check_login(self):
            return False

        def list_notes(self, b):
            raise AssertionError

        def refresh_token(self, b):
            return None

    rec = Rec()
    run_once(_settings(), Src(), store, rec, sleep=lambda _: None)
    assert "机票助手" in rec.titles[0]
