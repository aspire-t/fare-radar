import sqlite3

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


def test_migration_is_idempotent(tmp_path):
    import sqlite3

    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    store.initialize()
    cols = [r[1] for r in sqlite3.connect(store.db_path).execute("PRAGMA table_info(notes)")]
    assert "context" in cols


def test_migration_preserves_existing_notes(tmp_path):
    import sqlite3

    db = tmp_path / "state.sqlite3"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE bloggers (user_id TEXT PRIMARY KEY)")
    c.execute("CREATE TABLE notes (note_id TEXT PRIMARY KEY, blogger_user_id TEXT, title TEXT, xsec_token TEXT, first_seen_at TEXT)")
    c.execute("INSERT INTO notes VALUES ('n1','u1','旧帖','t','2026-01-01')")
    c.commit()
    c.close()
    Store(db).initialize()
    c = sqlite3.connect(db)
    assert c.execute("SELECT title, context FROM notes WHERE note_id='n1'").fetchone() == ("旧帖", "")
    c.close()


def test_commit_notes_writes_context(tmp_path):
    import sqlite3

    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    store.commit_notes([Note("n1", "u1", "标题", "t", context="正文内容")])
    c = sqlite3.connect(store.db_path)
    assert c.execute("SELECT context FROM notes WHERE note_id='n1'").fetchone()[0] == "正文内容"
    c.close()


def test_initialize_creates_llm_calls_table(tmp_path):
    s = Store(tmp_path / "s.db")
    s.initialize()
    with sqlite3.connect(s.db_path) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(llm_calls)").fetchall()}
    assert cols >= {"id", "note_id", "title", "verdict", "created_at"}


def test_record_llm_call(tmp_path):
    from fare_radar.models import Note
    s = Store(tmp_path / "s.db")
    s.initialize()
    s.record_llm_call(Note("n1", "u1", "五一机票", "tok"), "YES")
    s.record_llm_call(Note("n2", "u1", "上海往返日本", "tok"), "NO")
    with sqlite3.connect(s.db_path) as c:
        rows = c.execute(
            "SELECT note_id, title, verdict FROM llm_calls ORDER BY id"
        ).fetchall()
    assert rows == [("n1", "五一机票", "YES"), ("n2", "上海往返日本", "NO")]


def test_blogger_user_id_index_exists(tmp_path):
    s = Store(tmp_path / "s.db")
    s.initialize()
    with sqlite3.connect(s.db_path) as c:
        idx = c.execute("PRAGMA index_list(notes)").fetchall()
    names = {row[1] for row in idx}
    assert "idx_notes_blogger" in names


def test_cached_llm_verdict(tmp_path):
    from fare_radar.models import Note
    s = Store(tmp_path / "s.db")
    s.initialize()
    assert s.cached_llm_verdict("n1") is None
    s.record_llm_call(Note("n1", "u1", "标题", "tok"), "YES")
    assert s.cached_llm_verdict("n1") == "YES"
    s.record_llm_call(Note("n1", "u1", "标题", "tok"), "ERROR")
    assert s.cached_llm_verdict("n1") is None  # ERROR 不复用


def test_prune_llm_calls(tmp_path):
    import sqlite3
    from datetime import datetime, timedelta, timezone
    s = Store(tmp_path / "s.db")
    s.initialize()
    old = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
    new = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(s.db_path) as c:
        for i, ts in enumerate((old, new)):
            c.execute(
                "INSERT INTO llm_calls (note_id,title,verdict,created_at) VALUES (?,?,?,?)",
                (f"n{i}", "t", "YES", ts),
            )
    assert s.prune_llm_calls(keep_days=90) == 1
    with sqlite3.connect(s.db_path) as c:
        assert c.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0] == 1
