import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.filter import has_region, star_level
from fare_radar.models import Note
from fare_radar.store import Store
from fare_radar.watcher import run_once

UID = "6123689e000000000100930d"


def test_has_region_detects_region_words():
    assert has_region("上海往返东京")
    assert has_region("多地往返土耳其")
    assert not has_region("✈️快！元旦、春节含税800+起往返俄罗斯！")


def test_star_level_uses_context():
    title = "✈️快！元旦、春节含税800+起往返俄罗斯！"
    assert star_level(title) == 1
    context = "元旦、春节都有，多城市出发！3️⃣上海=海参崴，元旦，1k！"
    assert star_level(title + " " + context) >= 2


def test_note_has_context_field():
    n = Note("n1", UID, "标题", "tok", context="正文")
    assert n.context == "正文"


class RecordingNotifier:
    def __init__(self):
        self.calls = []

    def send(self, title, lines):
        self.calls.append(("text", title, lines))

    def send_notes(self, title, notes, names):
        self.calls.append(("notes", title, [n.title for n in notes], [n.context for n in notes]))


@pytest.fixture
def settings():
    return Settings(
        bloggers=[Blogger("h", UID, "博主A", "tok")],
        interval_seconds=1800,
        webhook_platform="feishu",
        webhook_url="https://h",
        webhook_secret=None,
        db_path=None,
    )


def _setup(tmp_path):
    store = Store(tmp_path / "s.db")
    store.initialize()
    store.mark_blogger_seen(UID, [])
    return store


def test_fetches_detail_only_when_title_lacks_region(tmp_path, settings):
    store = _setup(tmp_path)
    calls = []

    class Source:
        def check_login(self):
            return True

        def list_notes(self, b):
            return [
                Note("n1", UID, "上海往返东京1k8", "t1"),
                Note("n2", UID, "✈️快！元旦、春节含税800+起往返俄罗斯！", "t2"),
            ]

        def refresh_token(self, b):
            return None

        def get_note_detail(self, note):
            calls.append(note.note_id)
            return "多城市出发！上海=海参崴，元旦，1k！"

    notifier = RecordingNotifier()
    run_once(settings, Source(), store, notifier, sleep=lambda _: None)
    assert calls == ["n2"]


def test_enrich_condition_holiday_without_region(tmp_path, settings):
    store = _setup(tmp_path)
    calls = []

    class Source:
        def check_login(self):
            return True

        def list_notes(self, b):
            return [Note("n1", UID, "国庆澳洲悉尼", "t1")]

        def refresh_token(self, b):
            return None

        def get_note_detail(self, note):
            calls.append(note.note_id)
            return "上海出发 往返悉尼"

    run_once(settings, Source(), store, RecordingNotifier(), sleep=lambda _: None)
    assert calls == ["n1"]


def test_enrich_condition_no_holiday_no_region(tmp_path, settings):
    store = _setup(tmp_path)
    calls = []

    class Source:
        def check_login(self):
            return True

        def list_notes(self, b):
            return [Note("n2", UID, "2.3K直飞往返悉尼", "t2")]

        def refresh_token(self, b):
            return None

        def get_note_detail(self, note):
            calls.append(note.note_id)
            return "上海出发"

    run_once(settings, Source(), store, RecordingNotifier(), sleep=lambda _: None)
    assert calls == []


def test_enrich_condition_has_region(tmp_path, settings):
    store = _setup(tmp_path)
    calls = []

    class Source:
        def check_login(self):
            return True

        def list_notes(self, b):
            return [Note("n3", UID, "国庆上海往返悉尼", "t3")]

        def refresh_token(self, b):
            return None

        def get_note_detail(self, note):
            calls.append(note.note_id)
            return "whatever"

    run_once(settings, Source(), store, RecordingNotifier(), sleep=lambda _: None)
    assert calls == []


def test_context_is_persisted(tmp_path, settings):
    store = _setup(tmp_path)

    class Source:
        def check_login(self):
            return True

        def list_notes(self, b):
            return [Note("n1", UID, "国庆澳洲悉尼", "t1")]

        def refresh_token(self, b):
            return None

        def get_note_detail(self, note):
            return "上海出发 往返悉尼"

    run_once(settings, Source(), store, RecordingNotifier(), sleep=lambda _: None)
    import sqlite3

    c = sqlite3.connect(store.db_path)
    assert c.execute("SELECT context FROM notes WHERE note_id='n1'").fetchone()[0] == "上海出发 往返悉尼"
    c.close()


def test_hashtags_stripped_from_context(tmp_path, settings):
    store = _setup(tmp_path)
    stored = {}

    class Source:
        def check_login(self):
            return True

        def list_notes(self, b):
            return [Note("n1", UID, "春节不请假 2k2 往返北海道！香港出发", "t1")]

        def refresh_token(self, b):
            return None

        def get_note_detail(self, note):
            return "星宇航空正春节又放出低价票！#上海出发[话题]# #北海道[话题]#"

    class Capture:
        def send(self, title, lines):
            pass

        def send_notes(self, title, notes, names):
            stored["context"] = notes[0].context

    run_once(settings, Source(), store, Capture(), sleep=lambda _: None)
    assert "上海" not in stored["context"]
    assert "#" not in stored["context"]
    assert "正春节" in stored["context"]


def test_detail_failure_falls_back_to_title(tmp_path, settings):
    store = _setup(tmp_path)

    class Source:
        def check_login(self):
            return True

        def list_notes(self, b):
            return [Note("n2", UID, "✈️快！元旦、春节含税800+起往返俄罗斯！", "t2")]

        def refresh_token(self, b):
            return None

        def get_note_detail(self, note):
            raise RuntimeError("timeout")

    notifier = RecordingNotifier()
    result = run_once(settings, Source(), store, notifier, sleep=lambda _: None)
    assert notifier.calls[0][2] == ["✈️快！元旦、春节含税800+起往返俄罗斯！"]
    assert result.new_count == 1
