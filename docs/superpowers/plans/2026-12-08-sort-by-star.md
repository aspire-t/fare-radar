# Sort By Star Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 看板增加「星级优先」排序，与现有发布时间排序二选一。

**Architecture:** API 加 `sort` 参数（`time` 默认 / `star`），星级运行时算完后在服务端排序；前端加下拉，沿用 state/refresh 机制。

**Tech Stack:** Python 3.12、FastAPI、原生 HTML/JS、pytest

**Spec:** `docs/superpowers/specs/2026-12-08-sort-by-star-design.md`

## Global Constraints

- 星级是运行时 `star_level(title + context)`，不入库；排序在服务端完成。
- `sort` 只接受 `time` / `star`，非法值按 `time`。
- 同级按发布时间倒序；`time` 排序保持现有 `sort_notes` 行为。
- 测试命令：`.venv/bin/python -m pytest tests/ -q`

## Review Focus

- `sort=star` 按星级降序 → Task 1 `test_sort_star`。
- 同星级内按发布时间倒序 → Task 1 `test_sort_star_ties_by_time`。
- `sort=time` 与非法值保持原行为 → Task 1 `test_sort_time_default_and_invalid`。
- 前端自动刷新保留排序选择 → Task 2 实现 + Task 3 浏览器验证。

---

### Task 1: API 排序参数

**Files:**
- Modify: `src/fare_radar/web.py`
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: `filter.star_level`；现有 rows 的 `title/context/published_at`
- Produces: `GET /api/notes?sort=star|time`

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_sort_star(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    # 原笔记"测试笔记"是 1 星；加一条 5 星的
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)",
              ("60a000000000000001000000", "x", "正国庆上海往返东京5k", "t", "2020-01-01", ""))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={"sort": "star"})
    levels = [n["star_level"] for n in r.json()["notes"]]
    assert levels == sorted(levels, reverse=True)
    assert levels[0] == 5

def test_sort_star_ties_by_time(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    # 两条同为 1 星，note_id 前缀决定发布时间：新(60a...) 应排在旧(609a...) 前
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)",
              ("60b000000000000000000000", "x", "普通笔记两条", "t", "2026-12-02", ""))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={"sort": "star"})
    ids = [n["note_id"] for n in r.json()["notes"]]
    assert ids == ["60b000000000000000000000", "609a42f4000000000100956b"]

def test_sort_time_default_and_invalid(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)",
              ("60b000000000000000000000", "x", "正国庆上海往返东京5k", "t", "2026-12-02", ""))
    c.commit(); c.close()
    for params in ({}, {"sort": "bogus"}):
        r = populated_db.get("/api/notes", params=params)
        ids = [n["note_id"] for n in r.json()["notes"]]
        assert ids == ["60b000000000000000000000", "609a42f4000000000100956b"]
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

`api_notes` 签名加 `sort: str = ""`。在构造输出的循环之前，为每行算 `_star = star_level(f"{title} {context}")`。

排序：
- `sort == "star"`：`rows.sort(key=lambda r: (r["_star"], r["published_at"] or datetime.min.replace(tzinfo=TZ)), reverse=True)`——需要 `datetime`/`TZ` 导入（`from datetime import datetime` 和 `from .models import TZ`）。
- 否则（默认/非法）：`rows = sort_notes(rows)`（保持现有行为）。

输出循环里 `star_level` 用 `row["_star"]`（避免重复计算）。

注意：`_travel` 循环已存在，在其后加 `_star`。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/web.py tests/test_web_api.py
git commit -m "feat: sort notes by star level"
```

---

### Task 2: 前端排序下拉

**Files:**
- Modify: `src/fare_radar/static/index.html`

**Interfaces:**
- Consumes: `GET /api/notes?sort=`
- Produces: 用户可见的排序选择

- [ ] **Step 1: 实现前端**

筛选栏加一行：`<select id="sort"><option value="time">发布时间</option><option value="star">星级优先</option></select>`，与「应用」按钮同一行。

JS：
1. `state` 加 `sort: 'time'`。
2. `fetchNotes` 传 `sort`。
3. `apply()` 从 `$('sort').value` 读。
4. `refresh(true)` 自动沿用（现有机制）。

- [ ] **Step 2: 提交**

```bash
git add src/fare_radar/static/index.html
git commit -m "feat: sort selector in dashboard"
```

---

### Task 3: 端到端验证与文档

**Files:**
- Modify: `README.md`

- [ ] **Step 1: 全套测试**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 2: 重建并验证**

Run: `docker compose build fare-radar && docker compose up -d web && sleep 2`
Expected: 服务正常

- [ ] **Step 3: API 冒烟**

Run: `curl -s "http://127.0.0.1:8090/api/notes?sort=star&limit=3" | python3 -c "import sys,json; print([n['star_level'] for n in json.load(sys.stdin)['notes']])"`
Expected: 输出如 `[5, 5, 4]`（降序）

- [ ] **Step 4: 浏览器验证**

用 agent-browser 打开页面，切换「星级优先」，确认列表按星级降序；自动刷新后排序保持。

- [ ] **Step 5: README 更新并提交**

补充排序说明。
