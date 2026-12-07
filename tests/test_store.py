from fare_radar.models import Note
from fare_radar.store import Store


def test_find_new_notes_filters_known_ids(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    first = Note("n1", "4304988717", "标题一", "tok")
    store.mark_blogger_seen("4304988717", [first])
    assert store.find_new_notes("4304988717", [first]) == []
    second = Note("n2", "4304988717", "标题二", "tok")
    assert store.find_new_notes("4304988717", [first, second]) == [second]


def test_note_url_contains_token():
    note = Note("n1", "4304988717", "标题", "tok")
    assert "xsec_token=tok" in note.url and "/explore/n1" in note.url


def _nid(dt):
    return f"{int(dt.timestamp()):08x}" + "0" * 16


def test_latest_published_at_returns_max(tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Asia/Shanghai")
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    store.mark_blogger_seen(
        "4304988717",
        [
            Note(_nid(datetime(2026, 7, 1, tzinfo=tz)), "4304988717", "旧", "t"),
            Note(_nid(datetime(2026, 12, 1, tzinfo=tz)), "4304988717", "新", "t"),
        ],
    )
    assert store.latest_published_at("4304988717") == datetime(2026, 12, 1, tzinfo=tz)


def test_latest_published_at_none_for_unknown(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    assert store.latest_published_at("nobody") is None
