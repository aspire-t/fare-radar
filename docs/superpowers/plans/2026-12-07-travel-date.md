# Travel Date Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在看板按出行时间（标题里的「27年五一」「国庆」等）筛选，并在卡片显示每条笔记的出行时间。

**Architecture:** 新增 `travel_date.py` 从标题解析节日与年份（显式年份优先，无年份用发布时间推断）；API 加 `travel` 筛选参数、`travel_label` 响应字段与 `/api/travel-dates` 端点；前端加下拉并在卡片显示。

**Tech Stack:** Python 3.12、FastAPI、原生 HTML/JS、pytest

**Spec:** `docs/superpowers/specs/2026-12-07-travel-date-design.md`

## Global Constraints

- 不改 `notes` 表，出行时间从标题实时解析。
- 只解析 7 个节日（元旦/春节/清明/五一/端午/中秋/国庆），「正X」归一到对应节日。
- 农历节日日期只查 2026/2027 表；超出年份按固定日期近似。
- `travel` 参数格式 `YYYY-节日名`；`travel_label` 格式 `YYYY 节日名`。
- `TravelDate` 是 dataclass：`year: int, holiday: str, label: str, value: str`（value = `f"{year}-{holiday}"`）。
- 测试命令：`.venv/bin/python -m pytest tests/ -q`

## Review Focus

- 显式年份三种写法（27年五一 / 27五一 / 2027 五一）→ Task 1 `test_explicit_years`。
- 无年份按发布时间推断的边界（节日前/后 30 天）→ Task 1 `test_infer_year_*`。
- 多节日取第一个（元旦春节 → 元旦）→ Task 1 `test_multiple_holidays_take_first`。
- 无节日返回 None → Task 1 `test_no_holiday`。
- `travel_label` 与 `travel` 筛选值口径一致 → Task 2 `test_travel_label_matches_filter_value`。

---

### Task 1: 出行时间解析

**Files:**
- Create: `src/fare_radar/travel_date.py`
- Test: `tests/test_travel_date.py`

**Interfaces:**
- Consumes: `models.published_at_from_note_id`
- Produces: `TravelDate` dataclass；`parse_travel_date(title: str, published_at: datetime | None) -> TravelDate | None`

- [ ] **Step 1: 写失败测试**

```python
from datetime import datetime
from zoneinfo import ZoneInfo
from fare_radar.travel_date import parse_travel_date

TZ = ZoneInfo("Asia/Shanghai")

def test_explicit_years():
    for title in ("27年五一 上海往返巴厘岛", "27五一 北京3300往返欧洲", "2027 上海五一直飞"):
        d = parse_travel_date(title, datetime(2026, 11, 1, tzinfo=TZ))
        assert d is not None and d.year == 2027 and d.holiday == "五一"
        assert d.value == "2027-五一" and d.label == "2027 五一"

def test_normalized_zheng_holiday():
    d = parse_travel_date("正国庆 北京中亚直飞2600", datetime(2026, 11, 1, tzinfo=TZ))
    assert d.holiday == "国庆" and d.label == "2027 国庆"

def test_infer_year_future_holiday():
    # 2026-11 发的「五一」→ 2027 五一
    d = parse_travel_date("五一 上海往返东京", datetime(2026, 11, 1, tzinfo=TZ))
    assert d.year == 2027 and d.holiday == "五一"

def test_infer_year_past_holiday():
    # 2026-01 发的「五一」→ 2026 五一
    d = parse_travel_date("五一 上海往返东京", datetime(2026, 1, 15, tzinfo=TZ))
    assert d.year == 2026 and d.holiday == "五一"

def test_multiple_holidays_take_first():
    d = parse_travel_date("27年元旦五一往返伦敦", datetime(2026, 11, 1, tzinfo=TZ))
    assert d.holiday == "元旦"

def test_no_holiday():
    assert parse_travel_date("2.3K直飞往返悉尼", None) is None

def test_no_published_at_no_explicit_year():
    assert parse_travel_date("五一 上海往返东京", None) is None
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_travel_date.py -v`
Expected: FAIL with `ModuleNotFoundError: fare_radar.travel_date`

- [ ] **Step 3: 实现 `travel_date.py`**

节日日期表（月,日）：元旦(1,1)、清明(4,5)、五一(5,1)、端午(2026:6,19 / 2027:6,9)、中秋(2026:9,25 / 2027:9,15)、国庆(10,1)、春节(2026:2,17 / 2027:2,6)。农历节日超出 2026/2027 时按固定近似日期（端午 6-9、中秋 9-15、春节 2-6）。

解析顺序：
1. 显式年份 regex：`(20\d{2}|\d{2})年?` 紧跟或在前，`27`→2027，`26`→2026，其他两位年份只在 2026-2030 内接受；`2027` 四位直接用。
2. 找节日：按标题中出现位置排序取第一个，`正X` 归一。
3. 无显式年份：若 `published_at` 为 None 返回 None；否则对该节日在 published_at.year 的日期，若 `published_at > 节日日期 + 30 天`，年份 +1。
4. 无节日返回 None。

`label = f"{year} {holiday}"`，`value = f"{year}-{holiday}"`。

注意：无显式年份且 `published_at` 为 None 时直接返回 None（不做「用 now 替代」的推断）——避免把无法判断年份的笔记错误归类。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_travel_date.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/travel_date.py tests/test_travel_date.py
git commit -m "feat: parse travel date from note title"
```

---

### Task 2: API 筛选参数与 travel-dates 端点

**Files:**
- Modify: `src/fare_radar/web.py`
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: `travel_date.parse_travel_date`, `TravelDate`；notes 表 `title`, `published_at`（从 note_id 算）
- Produces: `GET /api/notes?travel=YYYY-节日`；响应字段 `travel_label`；`GET /api/travel-dates`

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_travel_filter(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)",
              ("60a000000000000001000000", "x", "27年五一 上海往返日本", "t", "2026-12-02", ""))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={"travel": "2027-五一"})
    assert r.json()["total"] == 1

def test_travel_label_matches_filter_value(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("UPDATE notes SET title=? WHERE note_id=?", ("27年五一 上海往返日本", "609a42f4000000000100956b"))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={"travel": "2027-五一"})
    note = r.json()["notes"][0]
    assert note["travel_label"] == "2027 五一"

def test_travel_dates_endpoint(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("UPDATE notes SET title=? WHERE note_id=?", ("27年五一 上海往返日本", "609a42f4000000000100956b"))
    c.commit(); c.close()
    r = populated_db.get("/api/travel-dates")
    assert r.status_code == 200
    assert {"value": "2027-五一", "label": "2027 五一", "count": 1} in r.json()
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -v`
Expected: FAIL

- [ ] **Step 3: 实现 API**

`api_notes` 签名加 `travel: str = ""`。在 q 过滤后、sort 前，对每行算 `parse_travel_date(row["title"], row["published_at"])`；`travel` 非空时只留 `td.value == travel` 的行。输出每条加 `travel_label`（`td.label` 或 `None`），用同一个 td，保证口径一致。

新增 `api_travel_dates()`：读全部 title + note_id，算 `parse_travel_date`，按 value 计数，返回 `[{"value","label","count"}]` 按 count 倒序。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/web.py tests/test_web_api.py
git commit -m "feat: travel date filter API"
```

---

### Task 3: 前端下拉与卡片显示

**Files:**
- Modify: `src/fare_radar/static/index.html`

**Interfaces:**
- Consumes: `GET /api/travel-dates`；`GET /api/notes` 响应新增 `travel_label`
- Produces: 用户可见的出行时间筛选与卡片显示

- [ ] **Step 1: 实现前端**

筛选栏加一行：`<select id="travel"><option value="">全部出行时间</option></select>`。

JS：
1. `state` 加 `travel: ''`。
2. `fetchNotes` 传 `travel` 参数。
3. `apply()` 从 `$('travel').value` 读。
4. `loadTravelDates()` 请求 `/api/travel-dates`，填充下拉，文本 `${label} (${count})`。
5. 初始化改为 `Promise.all([loadBloggers(), loadRoutes(), loadTravelDates()]).then(load)`，但要各自 catch 避免一个失败阻塞全部（沿用上次的教训）。
6. `render(note)` 的 meta 行在发布时间后追加 `note.travel_label ? ' · 出行 ' + note.travel_label : ''`。

- [ ] **Step 2: 提交**

```bash
git add src/fare_radar/static/index.html
git commit -m "feat: travel date filter in dashboard"
```

---

### Task 4: 端到端验证与文档

**Files:**
- Modify: `README.md`

- [ ] **Step 1: 全套测试**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 2: 重建并验证**

Run: `docker compose build fare-radar && docker compose up -d web && sleep 2`
Expected: web 容器正常

- [ ] **Step 3: API 冒烟**

Run: `curl -s http://127.0.0.1:8090/api/travel-dates | head -c 400`
Expected: 返回带 value/label/count 的列表

- [ ] **Step 4: 浏览器验证**

用 agent-browser 打开页面，确认出行时间下拉有选项、筛选后结果数变化、卡片显示「出行 2027 五一」、自动刷新保留筛选。

- [ ] **Step 5: README 更新并提交**

补充出行时间筛选说明（标题解析、无年份推断、只覆盖 7 个节日）。
