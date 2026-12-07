# Context Star Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让看板星级与推送一致——标题有节假日但缺出发地时读正文补出发地词，正文入库，看板用正文算星级。

**Architecture:** notes 表加 context 列（幂等 migration）；watcher 把正文抓取条件收紧为「有节假日且无地区词」，并让入库笔记带 context；web API 用 `star_level(title + context)` 算星级但不暴露正文。

**Tech Stack:** Python 3.12、FastAPI、SQLite、pytest

**Spec:** `docs/superpowers/specs/2026-12-07-context-star-design.md`

## Global Constraints

- Python >=3.11，现有依赖不变。
- 不改 `star_level` 规则本身，只在调用时把 context 拼进文本。
- 看板 API 响应不暴露 context 字段。
- 不回填历史数据的 context，旧帖 context 为空。
- 测试命令：`.venv/bin/python -m pytest tests/ -q`

## Review Focus

- migration 幂等：新库无 context 列、旧库有数据无 context 列，执行 `initialize()` 两次都成功 → Task 1 `test_migration_is_idempotent`、`test_migration_preserves_existing_notes`。
- 抓取条件：有节假日无地区词→抓；无节假日无地区词→不抓；有地区词→不抓 → Task 2 `test_enrich_condition_*`。
- 入库带 context：enrich 后的正文要出现在 commit 的行里 → Task 2 `test_context_is_persisted`。
- 看板星级用正文但 JSON 不泄露 → Task 3 `test_star_level_uses_context_in_api`、`test_context_not_in_response`。

---

### Task 1: Store 加 context 列与幂等 migration

**Files:**
- Modify: `src/fare_radar/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: `notes` 表现有 schema（`note_id, blogger_user_id, title, xsec_token, first_seen_at`）
- Produces: `Store.commit_notes(notes)` 写入 `context` 列；`Store.initialize()` 幂等添加列

- [ ] **Step 1: 写失败测试**

```python
def test_migration_is_idempotent(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    store.initialize()  # 两次不报错
    import sqlite3
    cols = [r[1] for r in sqlite3.connect(store.db_path).execute("PRAGMA table_info(notes)")]
    assert "context" in cols


def test_migration_preserves_existing_notes(tmp_path):
    import sqlite3
    db = tmp_path / "state.sqlite3"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE bloggers (user_id TEXT PRIMARY KEY)")
    c.execute("CREATE TABLE notes (note_id TEXT PRIMARY KEY, blogger_user_id TEXT, title TEXT, xsec_token TEXT, first_seen_at TEXT)")
    c.execute("INSERT INTO notes VALUES ('n1','u1','旧帖','t','2026-01-01')")
    c.commit(); c.close()
    Store(db).initialize()
    c = sqlite3.connect(db)
    assert c.execute("SELECT title, context FROM notes WHERE note_id='n1'").fetchone() == ("旧帖", "")
    c.close()


def test_commit_notes_writes_context(tmp_path):
    import sqlite3
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    from fare_radar.models import Note
    store.commit_notes([Note("n1", "u1", "标题", "t", context="正文内容")])
    c = sqlite3.connect(store.db_path)
    assert c.execute("SELECT context FROM notes WHERE note_id='n1'").fetchone()[0] == "正文内容"
    c.close()
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_store.py -v`
Expected: FAIL（context 列不存在）

- [ ] **Step 3: 实现 migration 与 context 写入**

`initialize()`：建表语句保持原样（新库也走 migration）；之后用 `PRAGMA table_info(notes)` 取列名，若 `"context"` 不在其中，执行 `ALTER TABLE notes ADD COLUMN context TEXT NOT NULL DEFAULT ''`。

`mark_blogger_seen` 和 `commit_notes` 的 INSERT 增加 `context` 列，值取 `note.context`。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_store.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/store.py tests/test_store.py
git commit -m "feat: persist note context with idempotent migration"
```

---

### Task 2: Watcher 收紧抓取条件并让入库笔记带 context

**Files:**
- Modify: `src/fare_radar/watcher.py`
- Test: `tests/test_enrich.py`

**Interfaces:**
- Consumes: `Note.context`；`filter.has_region`、`filter.HOLIDAY_KEYWORDS`；`NoteSource.get_note_detail`
- Produces: `_enrich_missing_region(notes, source) -> list[Note]`（条件收紧）；`run_once` 入库带 context

- [ ] **Step 1: 写失败测试（追加到 tests/test_enrich.py）**

```python
def test_enrich_condition_holiday_without_region(tmp_path, settings):
    store = _setup(tmp_path)
    calls = []
    class Source:
        def check_login(self): return True
        def list_notes(self, b):
            return [Note("n1", UID, "国庆澳洲悉尼", "t1")]
        def refresh_token(self, b): return None
        def get_note_detail(self, note):
            calls.append(note.note_id)
            return "上海出发 往返悉尼"
    run_once(settings, Source(), store, RecordingNotifier(), sleep=lambda _: None)
    assert calls == ["n1"]


def test_enrich_condition_no_holiday_no_region(tmp_path, settings):
    store = _setup(tmp_path)
    calls = []
    class Source:
        def check_login(self): return True
        def list_notes(self, b):
            return [Note("n2", UID, "2.3K直飞往返悉尼", "t2")]
        def refresh_token(self, b): return None
        def get_note_detail(self, note):
            calls.append(note.note_id)
            return "上海出发"
    run_once(settings, Source(), store, RecordingNotifier(), sleep=lambda _: None)
    assert calls == []


def test_enrich_condition_has_region(tmp_path, settings):
    store = _setup(tmp_path)
    calls = []
    class Source:
        def check_login(self): return True
        def list_notes(self, b):
            return [Note("n3", UID, "国庆上海往返悉尼", "t3")]
        def refresh_token(self, b): return None
        def get_note_detail(self, note):
            calls.append(note.note_id)
            return "whatever"
    run_once(settings, Source(), store, RecordingNotifier(), sleep=lambda _: None)
    assert calls == []


def test_context_is_persisted(tmp_path, settings):
    store = _setup(tmp_path)
    class Source:
        def check_login(self): return True
        def list_notes(self, b):
            return [Note("n1", UID, "国庆澳洲悉尼", "t1")]
        def refresh_token(self, b): return None
        def get_note_detail(self, note): return "上海出发 往返悉尼"
    run_once(settings, Source(), store, RecordingNotifier(), sleep=lambda _: None)
    import sqlite3
    c = sqlite3.connect(store.db_path)
    assert c.execute("SELECT context FROM notes WHERE note_id='n1'").fetchone()[0] == "上海出发 往返悉尼"
    c.close()
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_enrich.py -v`
Expected: FAIL（条件未按节假日判断、context 未入库）

- [ ] **Step 3: 修改 `_enrich_missing_region` 条件**

条件从 `if has_region(note.title): continue` 改为 `if has_region(note.title) or not any(k in note.title for k in HOLIDAY_KEYWORDS): continue`。导入 `HOLIDAY_KEYWORDS`。

- [ ] **Step 4: 让入库笔记带 context**

在 `run_once` 中，对 `new_notes` 整体调 `_enrich_missing_region` 得到 `enriched`，推送用 `enriched` 中 match_scope 的子集，入库用 `enriched`。注意：`pushable` 的水位线过滤在 enrich 之前完成，enrich 不改变 note_id，所以不影响水位线。

- [ ] **Step 5: 更新既有测试**

`tests/test_enrich.py::test_fetches_detail_only_when_title_lacks_region` 的原用例「✈️快！元旦、春节含税800+起往返俄罗斯！」有元旦/春节，仍会抓，保持不变。

- [ ] **Step 6: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 7: 提交**

```bash
git add src/fare_radar/watcher.py tests/test_enrich.py
git commit -m "feat: enrich notes with context when holiday and no region"
```

---

### Task 3: 看板 API 用正文算星级

**Files:**
- Modify: `src/fare_radar/web.py`
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: notes 表 `context` 列；`filter.star_level`
- Produces: `GET /api/notes` 的 `star_level` 基于 `title + context`，响应不含 context

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_star_level_uses_context_in_api(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("UPDATE notes SET context=? WHERE note_id=?", ("上海出发 往返日本", "609a42f4000000000100956b"))
    c.commit(); c.close()
    r = populated_db.get("/api/notes")
    note = r.json()["notes"][0]
    assert note["star_level"] == star_level("测试笔记 上海出发 往返日本")


def test_context_not_in_response(populated_db):
    r = populated_db.get("/api/notes")
    assert "context" not in r.json()["notes"][0]
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -v`
Expected: FAIL

- [ ] **Step 3: 修改 api_notes 与测试建表**

SELECT 加 `context` 列；构造输出时用 `star_level(f"{title} {context}")`。输出字段不变，不含 context。`tests/test_web_api.py` 有两处手工 `CREATE TABLE notes`（fixture 与 `test_blank_name_falls_back_to_id`），都要加 `context TEXT NOT NULL DEFAULT ''`。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/web.py tests/test_web_api.py
git commit -m "feat: dashboard star level uses note context"
```

---

### Task 4: 端到端验证与文档

**Files:**
- Modify: `README.md`
- Test: 无

- [ ] **Step 1: 全套测试**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 2: 重建镜像并跑一轮**

Run: `docker compose build fare-radar && docker compose up -d fare-radar web && sleep 2`
Expected: 服务正常，无 migration 报错

- [ ] **Step 3: 验证数据库 migration**

Run: `docker compose exec -T fare-radar python -c "import sqlite3; print([r[1] for r in sqlite3.connect('data/state.sqlite3').execute('PRAGMA table_info(notes)')])"`
Expected: 包含 `context`

- [ ] **Step 4: 文档**

README 补一句：标题有节假日但缺出发地时会读正文补星级，正文入库但不回填历史。提交。
