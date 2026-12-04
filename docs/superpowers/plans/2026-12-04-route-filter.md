# Route Filter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在看板上增加出发地/目的地结构化筛选和标题文本搜索兜底。

**Architecture:** 新增 `routes.py` 词表解析（纯函数、查询时实时算、不改表）；API 加 `origin/dest/q` 参数与 `/api/routes` 端点；前端加两个下拉和一个搜索框，沿用现有 state/refresh 机制。

**Tech Stack:** Python 3.12、FastAPI、原生 HTML/CSS/JS、pytest

**Spec:** `docs/superpowers/specs/2026-12-04-route-filter-design.md`

## Global Constraints

- 不改 `notes` 表结构，不加列，不回填历史数据。
- 不抓正文；`q` 只搜标题。
- 出发地/目的地都用精确词匹配（下拉选词表里的值），`q` 用子串匹配（大小写不敏感）。
- 两用词 `香港` 只归入目的地。
- `/api/routes` 返回 `[{"word": str, "count": int}]`，只列库中实际出现过的词，按 count 倒序。
- 测试命令：`.venv/bin/python -m pytest tests/ -q`

## Review Focus

- 两用词（香港飞东京 vs 大湾区往返香港）→ Task 1 `test_shared_keyword_goes_to_dest_only`。
- 标题里多个出发地词（"大湾区 江浙沪 圣诞跨年去澳洲"）→ Task 1 `test_multiple_origins`。
- 无路线标题（"燃油继续涨"）→ Task 1 `test_no_route`。
- 三个新参数与博主/时间叠加 → Task 2 `test_route_params_combine_with_existing_filters`。
- `/api/routes` 只返回实际出现过的词（空库返回空列表）→ Task 2 `test_routes_only_existing_words`。
- 前端自动刷新保留新筛选条件（否则 30 秒被打回）→ Task 3 实现 + Task 4 浏览器验证。

---

### Task 1: 词表与路线解析

**Files:**
- Create: `src/fare_radar/routes.py`
- Test: `tests/test_routes.py`

**Interfaces:**
- Consumes: 无（纯函数）
- Produces: `ORIGIN_KEYWORDS: tuple[str, ...]`、`DEST_KEYWORDS: tuple[str, ...]`、`parse_route(title: str) -> tuple[list[str], list[str]]`

- [ ] **Step 1: 写失败测试**

```python
from fare_radar.routes import parse_route, ORIGIN_KEYWORDS, DEST_KEYWORDS

def test_parse_route_normal():
    assert parse_route("27年五一 上海往返巴厘岛 2600") == (["上海"], ["巴厘岛"])

def test_parse_route_two_words_before_separator():
    origins, dests = parse_route("上海巴厘岛偏国庆 2600往返")
    assert "上海" in origins and "巴厘岛" in dests

def test_multiple_origins():
    origins, dests = parse_route("大湾区 江浙沪 圣诞跨年去澳洲直飞往返2.7k")
    assert "大湾区" in origins and "江浙沪" in origins
    assert "澳洲" in dests

def test_no_route():
    assert parse_route("燃油继续涨 应该1月要跌") == ([], [])

def test_shared_keyword_goes_to_dest_only():
    assert parse_route("香港飞东京单程160港币") == ([], ["香港", "东京"])
    assert parse_route("乐桃大湾区往返香港小促最低300hk") == (["大湾区"], ["香港"])

def test_dedup_and_order():
    origins, dests = parse_route("上海往返上海 日本")
    assert origins.count("上海") == 1
    assert "日本" in dests

def test_keywords_are_nonempty():
    assert len(ORIGIN_KEYWORDS) > 10
    assert len(DEST_KEYWORDS) > 10
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_routes.py -v`
Expected: FAIL with `ModuleNotFoundError: fare_radar.routes`

- [ ] **Step 3: 实现 `routes.py`**

`ORIGIN_KEYWORDS`：包含 `江浙沪, 长三角, 华东, 上海, 杭州, 南京, 苏州, 无锡, 宁波, 常州, 嘉兴, 绍兴, 南通, 温州, 合肥, 扬州, 徐州, 义乌, 昆山, 北京, 广州, 深圳, 天津, 成都, 重庆, 大湾区, 全国, 多地, 多城市, 多城, 北上广深`。

`DEST_KEYWORDS`：包含 `日本, 东京, 大阪, 韩国, 泰国, 清迈, 新加坡, 越南, 菲律宾, 印尼, 巴厘岛, 马来西亚, 柬埔寨, 暹粒, 缅甸, 欧洲, 意大利, 英国, 法国, 德国, 西班牙, 美国, 澳洲, 澳大利亚, 新西兰, 俄罗斯, 土耳其, 埃及, 肯尼亚, 中亚, 马代, 马尔代夫, 宿务, 贝加尔湖, 海参崴, 奥克兰, 伦敦, 香港, 新疆, 日韩, 东南亚`。

`SHARED_KEYWORDS = {"香港"}`：从 `ORIGIN_KEYWORDS` 中排除，只在 `DEST_KEYWORDS` 命中。

`parse_route(title)`：对 `ORIGIN_KEYWORDS`（去掉 shared）和 `DEST_KEYWORDS` 分别用 `k in title` 匹配，按词表顺序收集去重列表返回。空标题返回 `([], [])`。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_routes.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/routes.py tests/test_routes.py
git commit -m "feat: route keyword parsing"
```

---

### Task 2: API 参数与 routes 端点

**Files:**
- Modify: `src/fare_radar/web.py`
- Test: `tests/test_web_api.py`（追加）

**Interfaces:**
- Consumes: `parse_route`, `ORIGIN_KEYWORDS`, `DEST_KEYWORDS` from `routes`；现有 `app`, `configure`, `fetchNotes` 数据流
- Produces: `GET /api/notes` 新参数 `origin: str = ""`, `dest: str = ""`, `q: str = ""`；`GET /api/routes`

- [ ] **Step 1: 写失败测试（追加到 tests/test_web_api.py）**

```python
def test_route_params(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?)",
              ("60a000000000000001000000", "6123689e000000000100930d",
               "上海往返日本 2600", "t", "2026-12-02"))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={"origin": "上海"})
    assert r.json()["total"] == 1
    r = populated_db.get("/api/notes", params={"dest": "日本"})
    assert r.json()["total"] == 1
    r = populated_db.get("/api/notes", params={"q": "日本"})
    assert r.json()["total"] == 1

def test_route_params_combine_with_existing_filters(populated_db):
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?)",
              ("60a000000000000001000000", "6123689e000000000100930d",
               "上海往返日本 2600", "t", "2026-12-02"))
    c.commit(); c.close()
    r = populated_db.get("/api/notes", params={
        "blogger_id": "6123689e000000000100930d", "start": "2021-01-01",
        "end": "2021-12-31", "origin": "上海", "dest": "日本", "q": "2600",
    })
    assert r.json()["total"] == 1
    r = populated_db.get("/api/notes", params={"origin": "北京"})
    assert r.json()["total"] == 0

def test_q_is_case_insensitive(populated_db):
    r = populated_db.get("/api/notes", params={"q": "peach"})
    assert r.json()["total"] == 0  # 库里是中文"测试笔记"
    c = sqlite3.connect(str(app.state.db_path))
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?)",
              ("60a000000000000001000000", "x", "Peach促销", "t", "2026-12-02"))
    c.commit(); c.close()
    assert populated_db.get("/api/notes", params={"q": "peach"}).json()["total"] == 1

def test_routes_only_existing_words(populated_db):
    r = populated_db.get("/api/routes")
    assert r.status_code == 200
    body = r.json()
    assert all(set(item) == {"word", "count"} for item in body["origins"] + body["dests"])
    words = [item["word"] for item in body["origins"]]
    assert "上海" not in words  # 测试库只有"测试笔记"，无上海
    assert body["dests"] == []
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -v`
Expected: FAIL with  Unsupported query parameters ignored → assertions fail

- [ ] **Step 3: 修改 `api_notes`**

签名加 `origin: str = ""`, `dest: str = ""`, `q: str = ""`。

在读行之后、`filter_notes` 之前，对每行调 `parse_route(row["title"])` 得到 `origins/dests` 临时存入 row（以 `_origins`/`_dests` 键，输出时不含这两个键）。按参数过滤：
- `origin` 非空：只留 `origin in row["_origins"]`
- `dest` 非空：只留 `dest in row["_dests"]`
- `q` 非空：只留 `q.lower() in row["title"].lower()`

输出字段不变，**不得包含 `_origins`/`_dests`**。

- [ ] **Step 4: 实现 `GET /api/routes`**

读全部标题，对每个标题调 `parse_route`，按词累计命中笔记数（同一条笔记同一词只计一次）。返回 `{"origins": [...], "dests": [...]}`，每项 `{"word": w, "count": n}`，只保留 count>0 的词，按 count 倒序、同数按词表原序。

- [ ] **Step 5: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -v`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add src/fare_radar/web.py tests/test_web_api.py
git commit -m "feat: route filter API endpoints"
```

---

### Task 3: 前端筛选控件

**Files:**
- Modify: `src/fare_radar/static/index.html`

**Interfaces:**
- Consumes: `GET /api/routes` → `{"origins":[{word,count}], "dests":[...]}`；`GET /api/notes` 新增 `origin/dest/q` 参数
- Produces: 用户可见的筛选控件

- [ ] **Step 1: 实现前端改动**

在现有筛选栏下方加一行：

```html
<div class="row">
  <select id="origin"><option value="">全部出发地</option></select>
  <select id="dest"><option value="">全部目的地</option></select>
  <input type="text" id="q" placeholder="搜索标题…">
  <button class="primary" id="apply2">应用</button>
</div>
```

JS 改动：
1. `state` 增加 `origin: '', dest: '', q: ''`。
2. `fetchNotes()` 的 params 增加 state 里的 `origin/dest/q`（非空时 set）。
3. `apply()` 从 DOM 读新三个字段写入 state；`#apply2` 按钮绑定到 `apply()`；`q` 输入框按 Enter 触发 `apply()`。
4. 新增 `loadRoutes()`：请求 `/api/routes`，填充两个下拉，选项文本 `word (count)`，按返回顺序插入。
5. 初始化改为 `Promise.all([loadBloggers(), loadRoutes()]).then(load)`。
6. 现有 `refresh(true)` 机制自动沿用新 state，无需改动。

CSS：文本输入框样式与 `input[type="date"]` 一致（现有 `input[type="date"]` 选择器改为 `input` 通用选择器，保留 date）。

- [ ] **Step 2: 提交**

```bash
git add src/fare_radar/static/index.html
git commit -m "feat: route filter controls in dashboard"
```

---

### Task 4: 端到端验证与文档

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: Task 1-3 全部产物
- Produces: 可运行的带路线筛选的看板

- [ ] **Step 1: 构建镜像并重启**

Run: `docker compose build fare-radar && docker compose up -d web`
Expected: web 容器 Up

- [ ] **Step 2: API 冒烟**

Run: `curl -s "http://127.0.0.1:8090/api/routes" | head -c 300; echo; curl -s "http://127.0.0.1:8090/api/notes?origin=上海&limit=3" | head -c 400`
Expected: routes 返回带 count 的词列表；notes 返回上海出发的笔记

- [ ] **Step 3: 浏览器验证**

用 agent-browser 打开页面，确认两个下拉有选项、选「上海」+「日本」后结果数变化、搜索框输入关键词后能过滤、自动刷新后筛选条件保留。

- [ ] **Step 4: 更新 README**

在「数据看板」一节补充：出发地/目的地下拉、标题搜索、31% 覆盖率说明（自由文本解析的局限）。提交。

- [ ] **Step 5: 全套测试**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS
