# Weighted Sort Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把「星级优先」改成时间+星级加权排序（推荐排序），近期高星优先。

**Architecture:** `web.py` 的 `sort=star` 改为加权 score 排序（保留别名兼容）；前端下拉改名「推荐排序」、value 改 `smart`。

**Tech Stack:** Python 3.12、FastAPI、原生 HTML/JS、pytest

**Spec:** `docs/superpowers/specs/2026-12-08-weighted-sort-design.md`

## Global Constraints

- 公式：`score = star * 2 + max(0, 12 - age_days * 0.8)`，age_days 按秒算带小数。
- 时间以 `published_at` 为准，不用入库时间。
- `sort=smart` 和 `sort=star` 都走加权（别名兼容）；`sort=time`/空/非法保持原行为。
- 同分按发布时间倒序。
- 测试命令：`.venv/bin/python -m pytest tests/ -q`

## Review Focus

- 近期低星能排在远期高星前面（时间加成 > 星级差）→ Task 1 `test_weighted_time_beats_star`。
- 超过 15 天的老帖新鲜度归零，纯按星级 → Task 1 `test_weighted_old_posts_by_star`。
- 同分按时间倒序 → Task 1 `test_weighted_ties_by_time`。
- `sort=star` 别名兼容 → Task 1 `test_sort_star_alias`。
- 前端 value 改 smart 且自动刷新保留 → Task 2 + Task 3 验证。

---

### Task 1: 加权排序实现

**Files:**
- Modify: `src/fare_radar/web.py`
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: rows 的 `_star` / `published_at`；`datetime.now(TZ)`
- Produces: `sort=smart` / `sort=star` 走加权排序

- [ ] **Step 1: 写失败测试（追加）**

```python
def test_weighted_time_beats_star(populated_db):
    import sqlite3
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Asia/Shanghai")
    c = sqlite3.connect(str(app.state.db_path))
    # 用当前时间戳生成 note_id（前 8 位十六进制），确保 published_at 是今天
    today_hex = format(int(datetime.now(tz).timestamp()), "08x")
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)",
              (today_hex + "0000000000000000", "x", "不请假 上海往返东京 4k", "t", "2026-12-08", ""))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={"sort": "smart"})
    assert r.json()["notes"][0]["star_level"] == 4  # 今天 4 星压过 2021 年的旧 5 星


def test_weighted_old_posts_by_star(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    # 两条都超过 15 天：5 星的旧帖应排在 1 星的前面
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)",
              ("600000000000000000000000", "x", "正国庆上海往返东京5k", "t", "2020-01-01", ""))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={"sort": "smart"})
    levels = [n["star_level"] for n in r.json()["notes"]]
    assert levels == [5, 1]  # 旧 5 星 vs 旧 1 星，纯按星级


def test_sort_star_alias(populated_db):
    r = populated_db.get("/api/notes", params={"sort": "star"})
    assert r.status_code == 200  # 别名仍可用


def test_weighted_ties_by_time(populated_db):
    import sqlite3
    c = sqlite3.connect(str(app.state.db_path))
    # 两条同星级、发布时间不同 → 新的在前
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)",
              ("60b000000000000000000000", "x", "普通笔记两条", "t", "2026-12-02", ""))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={"sort": "smart"})
    ids = [n["note_id"] for n in r.json()["notes"]]
    assert ids == ["60b000000000000000000000", "609a42f4000000000100956b"]
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -v`
Expected: FAIL

- [ ] **Step 3: 实现加权排序**

`web.py` 的排序分支：
```python
if sort in ("smart", "star"):
    now = datetime.now(TZ)
    def score(r):
        pub = r["published_at"]
        age = (now - pub).total_seconds() / 86400 if pub else 999
        return r["_star"] * 2 + max(0.0, 12.0 - age * 0.8)
    rows.sort(key=lambda r: (score(r), r["published_at"] or datetime.min.replace(tzinfo=TZ)), reverse=True)
else:
    rows = sort_notes(rows)
```

注意 `test_weighted_time_beats_star` 的 note_id 动态生成，确保发布时间是今天——如果格式有问题，改用固定 `60f00000...`（约 2027 但会被 published_at_from_note_id 判为未来返回 None），那就用 `60b00000...`（约 2021-05-29）不够新。改用直接 monkeypatch 时间更可靠：在测试里 monkeypatch `fare_radar.web.datetime` 不方便。简化：让「近期 4 星」用 note_id 对应今天附近的十六进制——当前 2026-12 的前缀约 `6b1xxxxx`。测试里用 `6b1a0000` + 补零。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/web.py tests/test_web_api.py
git commit -m "feat: weighted smart sort by time and star"
```

---

### Task 2: 前端改名

**Files:**
- Modify: `src/fare_radar/static/index.html`

- [ ] **Step 1: 实现**

下拉第二项：`value="star"` 改为 `value="smart"`，文本「星级优先」改为「推荐排序」。

- [ ] **Step 2: 提交**

```bash
git add src/fare_radar/static/index.html
git commit -m "feat: rename star sort to smart sort in dashboard"
```

---

### Task 3: 验证与文档

**Files:**
- Modify: `README.md`

- [ ] **Step 1: 全套测试**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 2: 重建并验证**

Run: `docker compose build fare-radar && docker compose up -d web && sleep 2`
Expected: 服务正常

- [ ] **Step 3: API 冒烟**

Run: `curl -s "http://127.0.0.1:8090/api/notes?sort=smart&limit=6" | python3 -c "import sys,json; print([(n['star_level'],n['published_at'][:10]) for n in json.load(sys.stdin)['notes']])"`
Expected: 近期高星混合，不是老 5★ 霸榜

- [ ] **Step 4: 浏览器验证**

切换「推荐排序」，确认前几条是近期高星；自动刷新保留。

- [ ] **Step 5: README 更新并提交**

把排序说明改为「推荐排序（时间与星级加权）」，写公式。
