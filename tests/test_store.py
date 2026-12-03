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
