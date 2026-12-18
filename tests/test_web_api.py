import sqlite3

import pytest
from fastapi.testclient import TestClient

from fare_radar.web import app, configure


@pytest.fixture
def populated_db(tmp_path, monkeypatch):
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><head><title>test</title></head></html>")
    monkeypatch.setattr("fare_radar.web.__file__", str(tmp_path / "web.py"))

    db = tmp_path / "state.sqlite3"
    c = sqlite3.connect(db)
    c.execute(
        "CREATE TABLE notes (note_id TEXT PRIMARY KEY, blogger_user_id TEXT, "
        "title TEXT, xsec_token TEXT, first_seen_at TEXT, context TEXT NOT NULL DEFAULT '')"
    )
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("609a42f4000000000100956b", "6123689e000000000100930d", "测试笔记", "SECRET_TOKEN", "2026-12-02T00:00:00", ""),
    )
    c.commit()
    c.close()
    cfg = tmp_path / "bloggers.yaml"
    cfg.write_text(
        "bloggers:\n  - handle: X\n    user_id: '6123689e000000000100930d'\n"
        "    name: 测试博主\n    xsec_token: t\n"
    )
    configure(db, cfg)
    return TestClient(app)


def test_api_notes_returns_filtered_data(populated_db):
    r = populated_db.get(
        "/api/notes",
        params={"blogger_id": "6123689e000000000100930d", "start": "2021-01-01", "end": "2021-12-31"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1
    note = body["notes"][0]
    assert note["title"] == "测试笔记"
    assert note["blogger_name"] == "测试博主"
    assert note["star_level"] == 1
    assert "published_at" in note


def test_api_response_has_no_token(populated_db):
    r = populated_db.get("/api/notes")
    assert "SECRET_TOKEN" not in r.text
    assert "xsec_token" not in r.json()["notes"][0]


def test_unknown_blogger_falls_back_to_id(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("60a000000000000001000000", "deadbeef0000000000000000", "无名博主笔记", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    r = populated_db.get("/api/notes")
    names = [n["blogger_name"] for n in r.json()["notes"]]
    assert any("deadbeef" in n for n in names)


def test_blank_name_falls_back_to_id(tmp_path, monkeypatch):
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>")
    monkeypatch.setattr("fare_radar.web.__file__", str(tmp_path / "web.py"))

    db = tmp_path / "state.sqlite3"
    c = sqlite3.connect(db)
    c.execute(
        "CREATE TABLE notes (note_id TEXT PRIMARY KEY, blogger_user_id TEXT, "
        "title TEXT, xsec_token TEXT, first_seen_at TEXT, context TEXT NOT NULL DEFAULT '')"
    )
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("609a42f4000000000100956b", "deadbeef0000000000000000", "测试", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    cfg = tmp_path / "bloggers.yaml"
    cfg.write_text(
        "bloggers:\n  - handle: ''\n    user_id: 'deadbeef0000000000000000'\n"
        "    name: ''\n    xsec_token: t\n"
    )
    configure(db, cfg)
    r = TestClient(app).get("/api/notes")
    assert r.json()["notes"][0]["blogger_name"] == "deadbeef"


def test_api_bloggers(populated_db):
    r = populated_db.get("/api/bloggers")
    assert r.status_code == 200
    assert r.json()[0]["name"] == "测试博主"
    assert r.json()[0]["note_count"] == 1


def test_go_redirects_with_token(populated_db):
    r = populated_db.get("/go/609a42f4000000000100956b", follow_redirects=False)
    assert r.status_code == 302
    assert "xsec_token=SECRET_TOKEN" in r.headers["location"]


def test_root_serves_html(populated_db):
    r = populated_db.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]


def test_route_params(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("60a000000000000001000000", "6123689e000000000100930d", "上海往返日本 2600", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    for params in ({"origin": "上海"}, {"dest": "日本"}, {"q": "日本"}):
        r = populated_db.get("/api/notes", params=params)
        assert r.json()["total"] == 1, params


def test_route_params_combine_with_existing_filters(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("60a000000000000001000000", "6123689e000000000100930d", "上海往返日本 2600", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    r = populated_db.get(
        "/api/notes",
        params={
            "blogger_id": "6123689e000000000100930d", "start": "2021-01-01",
            "end": "2021-12-31", "origin": "上海", "dest": "日本", "q": "2600",
        },
    )
    assert r.json()["total"] == 1
    assert populated_db.get("/api/notes", params={"origin": "北京"}).json()["total"] == 0


def test_q_is_case_insensitive(populated_db):
    assert populated_db.get("/api/notes", params={"q": "peach"}).json()["total"] == 0
    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("60a000000000000001000000", "x", "Peach促销", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    assert populated_db.get("/api/notes", params={"q": "peach"}).json()["total"] == 1


def test_api_notes_works_without_context_column(tmp_path, monkeypatch):
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>")
    monkeypatch.setattr("fare_radar.web.__file__", str(tmp_path / "web.py"))
    db = tmp_path / "legacy.sqlite3"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE notes (note_id TEXT PRIMARY KEY, blogger_user_id TEXT, title TEXT, xsec_token TEXT, first_seen_at TEXT)")
    c.execute("INSERT INTO notes VALUES ('609a42f4000000000100956b','u1','旧帖','t','2026-12-02')")
    c.commit()
    c.close()
    cfg = tmp_path / "bloggers.yaml"
    cfg.write_text("bloggers: []\n")
    configure(db, cfg)
    r = TestClient(app).get("/api/notes")
    assert r.status_code == 200
    assert r.json()["total"] == 1


def test_star_level_uses_context_in_api(populated_db):
    """正文的请假信号参与星级计算：正五一+上海本应 5 星，正文请假降到 3 星。"""
    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "UPDATE notes SET title=?, context=? WHERE note_id=?",
        ("正五一上海往返美国4299", "请3玩7天", "609a42f4000000000100956b"),
    )
    c.commit()
    c.close()
    r = populated_db.get("/api/notes")
    note = r.json()["notes"][0]
    assert note["star_level"] == 3


def test_context_not_in_response(populated_db):
    r = populated_db.get("/api/notes")
    assert "context" not in r.json()["notes"][0]


def test_weighted_time_beats_star(populated_db):
    import sqlite3
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from datetime import timedelta

    tz = ZoneInfo("Asia/Shanghai")
    now = datetime.now(tz)
    today_hex = format(int(now.timestamp()), "08x")
    five_days_hex = format(int((now - timedelta(days=5)).timestamp()), "08x")
    c = sqlite3.connect(str(app.state.db_path))
    # 5 天前 5★（score = 10 + 12 - 4 = 18）vs 今天 1★（score = 2 + 12 = 14）
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        (five_days_hex + "0000000000000001", "x", "正国庆上海往返东京5k", "t", "2026-12-03", ""),
    )
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        (today_hex + "0000000000000000", "x", "普通笔记 1 星", "t", "2026-12-08", ""),
    )
    c.commit()
    c.close()
    # 时间排序下今天的 1★ 在前；加权排序下 5 天前的 5★ 应压过它
    r = populated_db.get("/api/notes", params={"sort": "smart"})
    assert r.json()["notes"][0]["star_level"] == 5
    r = populated_db.get("/api/notes")
    assert r.json()["notes"][0]["star_level"] == 1


def test_weighted_old_posts_by_star(populated_db):
    import sqlite3

    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("600000000000000000000000", "x", "正国庆上海往返东京5k", "t", "2020-01-01", ""),
    )
    c.commit()
    c.close()
    r = populated_db.get("/api/notes", params={"sort": "smart"})
    assert [n["star_level"] for n in r.json()["notes"]] == [5, 1]


def test_sort_star_alias(populated_db):
    assert populated_db.get("/api/notes", params={"sort": "star"}).status_code == 200


def test_weighted_ties_by_time(populated_db):
    import sqlite3

    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("60b000000000000000000000", "x", "普通笔记两条", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    r = populated_db.get("/api/notes", params={"sort": "smart"})
    assert [n["note_id"] for n in r.json()["notes"]] == [
        "60b000000000000000000000", "609a42f4000000000100956b"
    ]


def test_sort_star(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    # 5 星笔记发布时间早于现有 1 星笔记（609a → 2021-05）
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("600000000000000000000000", "x", "正国庆上海往返东京5k", "t", "2020-01-01", ""),
    )
    c.commit()
    c.close()
    r = populated_db.get("/api/notes", params={"sort": "star"})
    levels = [n["star_level"] for n in r.json()["notes"]]
    assert levels == [5, 1]
    # 默认按时间：1 星（新）在前，5 星（旧）在后
    r = populated_db.get("/api/notes")
    assert [n["star_level"] for n in r.json()["notes"]] == [1, 5]


def test_sort_star_ties_by_time(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    # 5 星最早；两条 1 星中 60b(2021-05-29) 比 609a(2021-05-11) 新
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("600000000000000000000000", "x", "正国庆上海往返东京5k", "t", "2020-01-01", ""),
    )
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("60b000000000000000000000", "x", "普通笔记两条", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    r = populated_db.get("/api/notes", params={"sort": "star"})
    ids = [n["note_id"] for n in r.json()["notes"]]
    assert ids == ["600000000000000000000000", "60b000000000000000000000", "609a42f4000000000100956b"]


def test_sort_time_default_and_invalid(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("60b000000000000000000000", "x", "正国庆上海往返东京5k", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    for params in ({}, {"sort": "bogus"}):
        r = populated_db.get("/api/notes", params=params)
        ids = [n["note_id"] for n in r.json()["notes"]]
        assert ids == ["60b000000000000000000000", "609a42f4000000000100956b"]


def test_travel_filter(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("60a000000000000001000000", "x", "27年五一 上海往返日本", "t", "2026-12-02", ""),
    )
    c.commit()
    c.close()
    r = populated_db.get("/api/notes", params={"travel": "2027-五一"})
    assert r.json()["total"] == 1


def test_travel_label_matches_filter_value(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("UPDATE notes SET title=? WHERE note_id=?", ("27年五一 上海往返日本", "609a42f4000000000100956b"))
    c.commit()
    c.close()
    r = populated_db.get("/api/notes", params={"travel": "2027-五一"})
    assert r.json()["notes"][0]["travel_label"] == "2027 五一"


def test_travel_dates_endpoint(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("UPDATE notes SET title=? WHERE note_id=?", ("27年五一 上海往返日本", "609a42f4000000000100956b"))
    c.commit()
    c.close()
    r = populated_db.get("/api/travel-dates")
    assert r.status_code == 200
    assert {"value": "2027-五一", "label": "2027 五一", "count": 1} in r.json()


def test_routes_only_existing_words(populated_db):
    r = populated_db.get("/api/routes")
    assert r.status_code == 200
    body = r.json()
    assert all(set(item) == {"word", "count"} for item in body["origins"] + body["dests"])
    assert "上海" not in [item["word"] for item in body["origins"]]
    assert body["dests"] == []


def test_llm_calls_empty_on_old_db(populated_db):
    import sqlite3
    with sqlite3.connect(str(app.state.db_path)) as c:
        c.execute("DROP TABLE IF EXISTS llm_calls")
    r = populated_db.get("/api/llm-calls")
    assert r.status_code == 200
    assert r.json() == {"total": 0, "calls": []}


def test_llm_calls_pagination(populated_db):
    import sqlite3
    with sqlite3.connect(str(app.state.db_path)) as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS llm_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "note_id TEXT, title TEXT, verdict TEXT, created_at TEXT)"
        )
        for i in range(5):
            c.execute(
                "INSERT INTO llm_calls (note_id,title,verdict,created_at) VALUES (?,?,?,?)",
                (f"n{i}", f"标题{i}", "YES", f"2026-12-14T0{i}:00:00+00:00"),
            )
    r = populated_db.get("/api/llm-calls", params={"limit": 2, "offset": 0})
    body = r.json()
    assert body["total"] == 5
    assert len(body["calls"]) == 2
    assert body["calls"][0]["title"] == "标题4"
    assert populated_db.get("/api/llm-calls", params={"limit": 2, "offset": 2}).json()["calls"][0]["title"] == "标题2"


def test_rows_cache_invalidates_on_db_change(populated_db):
    from fare_radar import web

    web._rows_cache.clear()
    assert len(web._load_rows()) == 1
    assert len(web._load_rows()) == 1  # 缓存命中

    c = sqlite3.connect(str(app.state.db_path))
    c.execute(
        "INSERT INTO notes VALUES (?,?,?,?,?,?)",
        ("new-note", "6123689e000000000100930d", "新笔记", "t", "2026-12-16", ""),
    )
    c.commit()
    c.close()
    assert len(web._load_rows()) == 2  # mtime/size 变化 → 重算
    web._rows_cache.clear()


def test_healthz(populated_db):
    r = populated_db.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_star_filter(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("UPDATE notes SET title=? WHERE note_id=?", ("正五一上海往返美国4299", "609a42f4000000000100956b"))
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)", ("n-low", "6123689e000000000100930d", "普通笔记", "t", "2026-12-16", ""))
    c.commit()
    c.close()
    r = populated_db.get("/api/notes", params={"star": "4"})
    assert r.json()["total"] == 1
    assert r.json()["notes"][0]["title"] == "正五一上海往返美国4299"


def test_ad_verdict_in_notes(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("CREATE TABLE IF NOT EXISTS llm_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, note_id TEXT, title TEXT, verdict TEXT, created_at TEXT)")
    c.execute("INSERT INTO llm_calls (note_id,title,verdict,created_at) VALUES (?,?,?,?)",
              ("609a42f4000000000100956b", "测试笔记", "YES", "2026-12-16T00:00:00+00:00"))
    c.commit()
    c.close()
    r = populated_db.get("/api/notes")
    assert r.json()["notes"][0]["ad_verdict"] == "YES"


def test_note_context_endpoint(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("UPDATE notes SET context=? WHERE note_id=?",
              ("正文内容第一行\n第二行", "609a42f4000000000100956b"))
    c.commit()
    c.close()
    r = populated_db.get("/api/note/609a42f4000000000100956b")
    assert r.status_code == 200
    data = r.json()
    assert data["note_id"] == "609a42f4000000000100956b"
    assert data["context"] == "正文内容第一行\n第二行"


def test_note_context_endpoint_missing(populated_db):
    r = populated_db.get("/api/note/does-not-exist")
    assert r.status_code == 404


def test_notes_have_has_context_flag(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("UPDATE notes SET context=? WHERE note_id=?", ("有正文", "609a42f4000000000100956b"))
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)",
              ("60a000000000000000000000", "6123689e000000000100930d", "无正文笔记", "t", "2026-12-16", ""))
    c.commit()
    c.close()
    notes = populated_db.get("/api/notes").json()["notes"]
    by_id = {n["note_id"]: n for n in notes}
    assert by_id["609a42f4000000000100956b"]["has_context"] is True
    assert by_id["60a000000000000000000000"]["has_context"] is False
