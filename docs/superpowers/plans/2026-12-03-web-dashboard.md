# Web Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 做一个本机网页，按博主和发布时间筛选 SQLite 里的 1322 条笔记。

**Architecture:** 独立 Web 容器复用 fare-radar 镜像，只读挂载数据库，FastAPI 提供 API + 单页原生 HTML 前端；发布时间从 note_id 前 8 位实时提取，不改表。

**Tech Stack:** Python 3.12、FastAPI、uvicorn、原生 HTML/CSS/JS、pytest

**Spec:** `docs/superpowers/specs/2026-12-03-web-dashboard-design.md`

## Global Constraints

- Python >=3.11，现有项目依赖 PyYAML/httpx/mcp，新增 `fastapi>=0.110`、`uvicorn>=0.27`。
- Web 只绑 `127.0.0.1:8090`，不加认证。
- `xsec_token` 不得出现在任何 API 响应或 HTML 中。
- 时区固定 `Asia/Shanghai`。
- 数据库路径容器内 `/app/data/state.sqlite3`，本地测试用 `tmp_path`。
- 测试命令统一 `.venv/bin/python -m pytest ...`（本地）；容器内无 venv 时用项目自带 Python。

## Review Focus

- 时间未知的笔记（note_id 前 8 位非法/越界）：时间筛选时排除，「全部」时排最后 → Task 1 `test_invalid_note_id_returns_none`、`test_unknown_time_excluded_from_filter`。
- 日期区间含端点 + 只给一端 → Task 1 `test_date_range_inclusive`、`test_open_ended_range`。
- Token 泄露：`/api/notes` 响应与 HTML 源码不得含 xsec_token → Task 2 `test_api_response_has_no_token`、Task 4 集成验证。
- 博主昵称缺失（yaml 里没有的 user_id）→ Task 2 `test_unknown_blogger_falls_back_to_id`.
- 刷新保留筛选条件（否则每 30 秒被打回全部）→ Task 3 前端实现，集成验证。

---

### Task 1: 数据层——发布时间提取与筛选

**Files:**
- Create: `src/fare_radar/web_data.py`
- Test: `tests/test_web_data.py`

**Interfaces:**
- Consumes: `notes` 表 schema（`note_id, blogger_user_id, title, xsec_token, first_seen_at`）
- Produces: `published_at_from_note_id(note_id: str) -> datetime | None`（aware datetime，Asia/Shanghai）；`filter_notes(rows: list[dict], blogger_id: str | None, start: date | None, end: date | None) -> list[dict]`；`sort_notes(rows: list[dict]) -> list[dict]`

- [ ] **Step 1: 写失败测试**

```python
from datetime import date, datetime
from zoneinfo import ZoneInfo
import pytest
from fare_radar.web_data import published_at_from_note_id, filter_notes, sort_notes

TZ = ZoneInfo("Asia/Shanghai")

def test_published_at_from_note_id():
    dt = published_at_from_note_id("609a42f4000000000100956b")
    assert dt == datetime(2021, 5, 11, 16, 40, 20, tzinfo=TZ)

def test_invalid_note_id_returns_none():
    assert published_at_from_note_id("nothex!!!!") is None
    assert published_at_from_note_id("00000000" + "0" * 16) is None  # 1970, too old

def test_filter_by_blogger_and_date_range():
    rows = [
        {"note_id": "609a42f4" + "0" * 16, "blogger_user_id": "A", "published_at": datetime(2021, 5, 11, 16, 40, tzinfo=TZ)},
        {"note_id": "60a00000" + "0" * 16, "blogger_user_id": "B", "published_at": datetime(2021, 5, 16, 1, 8, tzinfo=TZ)},
        {"note_id": "bad", "blogger_user_id": "A", "published_at": None},
    ]
    out = filter_notes(rows, blogger_id="A", start=date(2021, 5, 1), end=date(2021, 5, 11))
    assert len(out) == 1 and out[0]["blogger_user_id"] == "A"

def test_date_range_inclusive():
    rows = [{"note_id": "609a42f4" + "0" * 16, "published_at": datetime(2021, 5, 11, 10, tzinfo=TZ)}]
    assert len(filter_notes(rows, None, date(2021, 5, 11), date(2021, 5, 11))) == 1

def test_open_ended_range():
    rows = [
        {"note_id": "609a42f4" + "0" * 16, "published_at": datetime(2021, 5, 11, 16, 40, tzinfo=TZ)},
        {"note_id": "60a00000" + "0" * 16, "published_at": datetime(2021, 5, 16, 1, 8, tzinfo=TZ)},
    ]
    assert len(filter_notes(rows, None, date(2021, 5, 12), None)) == 1
    assert len(filter_notes(rows, None, None, date(2021, 5, 12))) == 1

def test_unknown_time_excluded_from_filter():
    rows = [
        {"note_id": "bad", "published_at": None},
        {"note_id": "609a42f4" + "0" * 16, "published_at": datetime(2021, 5, 11, tzinfo=TZ)},
    ]
    assert len(filter_notes(rows, None, None, None)) == 2  # 全部时保留
    assert len(filter_notes(rows, None, date(2021, 1, 1), None)) == 1  # 有时间筛选时排除
    assert sort_notes(rows)[-1]["note_id"] == "bad"  # 排最后
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_web_data.py -v`
Expected: FAIL with `ModuleNotFoundError: fare_radar.web_data`

- [ ] **Step 3: 实现 `web_data.py`**

`published_at_from_note_id`：取前 8 位 `int(s[:8], 16)`，`datetime.fromtimestamp(ts, TZ)`；非法格式或结果早于 2000-01-01、晚于「现在+1天」返回 `None`。

`filter_notes`：按 `blogger_id`（非空时精确匹配）和 `start/end` 过滤。`published_at is None` 的行：任何时候给了 `start` 或 `end` 都排除，都没给则保留。`start` 比较 `.date() >= start`，`end` 比较 `.date() <= end`。

`sort_notes`：`published_at` 倒序，`None` 排最后；稳定排序。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_web_data.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/web_data.py tests/test_web_data.py
git commit -m "feat: web data helpers for publish time and filtering"
```

---

### Task 2: API 层——FastAPI 端点

**Files:**
- Create: `src/fare_radar/web.py`
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: `published_at_from_note_id`, `filter_notes`, `sort_notes` from `web_data`；`filter.star_level(title) -> int`；`config/bloggers.yaml`（`user_id -> name`）
- Produces: FastAPI app 实例 `app`；端点 `GET /`、`GET /api/bloggers`、`GET /api/notes`、`GET /go/{note_id}`

- [ ] **Step 1: 写失败测试**

```python
import pytest
from fastapi.testclient import TestClient
from fare_radar.web import app, configure

@pytest.fixture
def populated_db(tmp_path):
    import sqlite3
    db = tmp_path / "state.sqlite3"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE notes (note_id TEXT PRIMARY KEY, blogger_user_id TEXT, title TEXT, xsec_token TEXT, first_seen_at TEXT)")
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?)", ("609a42f4000000000100956b", "6123689e000000000100930d", "测试笔记", "SECRET_TOKEN", "2026-12-02T00:00:00"))
    c.commit(); c.close()
    cfg = tmp_path / "bloggers.yaml"
    cfg.write_text("bloggers:\n  - handle: X\n    user_id: '6123689e000000000100930d'\n    name: 测试博主\n    xsec_token: t\n")
    configure(db, cfg)
    return TestClient(app)

def test_api_notes_returns_filtered_data(populated_db):
    r = populated_db.get("/api/notes", params={"blogger_id": "6123689e000000000100930d", "start": "2021-01-01", "end": "2021-12-31"})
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
    import sqlite3
    c = sqlite3.connect(str(populated_db.app.state.db_path))
    c.execute("INSERT INTO notes VALUES (?,?,?,?,?)", ("60a000000000000001000000", "deadbeef0000000000000000", "无名博主笔记", "t", "2026-12-02"))
    c.commit(); c.close()
    r = populated_db.get("/api/notes")
    names = [n["blogger_name"] for n in r.json()["notes"]]
    assert any("deadbeef" in n for n in names)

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
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -v`
Expected: FAIL with `ModuleNotFoundError: fare_radar.web`

- [ ] **Step 3: 实现 `web.py`**

模块级 `app = FastAPI()`，`configure(db_path: Path, config_path: Path)` 把路径存到 `app.state`，并加载 `user_id -> name` 映射。若未调用 `configure`，端点返回 503。

`GET /api/bloggers`：从 `notes` 表按 `blogger_user_id` 分组计数，映射昵称（缺失则用 `user_id[:8]`），按 `note_count` 倒序返回。

`GET /api/notes`：参数 `blogger_id: str = ""`, `start: str = ""`, `end: str = ""`, `limit: int = 50`, `offset: int = 0`。解析 `YYYY-MM-DD` 为 `date`，非法日期返回 400。读全部行 → 为每行算 `published_at` → `filter_notes` → `sort_notes` → 分页。每行输出 `note_id / title / blogger_name / published_at (ISO 或 None) / star_level`，**不含 xsec_token**。重复用 `sort_notes` 的稳定顺序。

`GET /go/{note_id}`：查库取 `xsec_token`，`urlencode` 后 302 到 `https://www.xiaohongshu.com/explore/{note_id}?xsec_token=...&xsec_source=pc_user`；查不到返回 404。

`GET /`：返回同目录 `static/index.html` 的 `FileResponse`。

`uvicorn` 启动入口：`if __name__ == "__main__": configure(Path("/app/data/state.sqlite3"), Path("/app/config/bloggers.yaml")); uvicorn.run(app, host="127.0.0.1", port=8090)`。容器内 host 用 `0.0.0.0`（由 compose 的 `127.0.0.1:8090:8090` 限制外部访问）。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/web.py tests/test_web_api.py
git commit -m "feat: dashboard API endpoints"
```

---

### Task 3: 前端单页

**Files:**
- Create: `src/fare_radar/static/index.html`
- Test: 无单测；Task 5 集成验证

**Interfaces:**
- Consumes: `GET /api/bloggers` 返回 `[{user_id, name, note_count}]`；`GET /api/notes` 返回 `{total, notes:[{note_id,title,blogger_name,published_at,star_level}]}`
- Produces: 用户可见页面

- [ ] **Step 1: 实现 `index.html`**

单个 HTML 文件内联 CSS 和 JS，无外部依赖。结构：

- 顶部标题「fare-radar 数据看板」+ 概览数字：博主数、笔记总数、当前结果数。
- 筛选栏：`<select id="blogger">`（首项「全部博主」）、`<input type="date" id="start">`、`<input type="date" id="end">`、快捷按钮（近 7 天/近 30 天/今年/全部）、「应用」按钮。
- 列表容器 `<div id="list">`，每条卡片显示：`★` 重复 `star_level` 次 + 标题 + `blogger_name` + `published_at`（格式化为 `YYYY-MM-DD HH:MM`，空值显示「时间未知」）+ `<a href="/go/{note_id}">查看笔记 →</a>`。
- 底部分页：「加载更多」按钮，点击后 `offset += 50` 追加。
- `state` 对象保存当前筛选条件；`apply()` 函数从 DOM 读条件 → 请求 API → 渲染；`load()` 在页面加载和每 30 秒调用一次，使用 `state` 而非 DOM 当前值（避免打断用户正在输入的筛选）。`document.visibilityState === "hidden"` 时跳过自动刷新。
- 快捷按钮点击时设置日期输入框并调用 `apply()`。
- 空结果显示「没有匹配的笔记」。
- CSS：浅色背景、卡片列表、系统字体、移动端可读。星级用 `★`/`☆` 字符。

- [ ] **Step 2: 提交**

```bash
git add src/fare_radar/static/index.html
git commit -m "feat: dashboard single-page frontend"
```

---

### Task 4: 容器集成

**Files:**
- Modify: `pyproject.toml`（加依赖）
- Modify: `Dockerfile`（复制 static 目录）
- Modify: `docker-compose.yml`（加 web 服务）

**Interfaces:**
- Consumes: Task 2 `fare_radar.web`，Task 3 `static/index.html`
- Produces: 可运行的 `docker compose up -d`

- [ ] **Step 1: 修改三个配置文件**

`pyproject.toml` dependencies 加 `"fastapi>=0.110"`, `"uvicorn>=0.27"`。

`Dockerfile` 在 `COPY src/ src/` 之后确认 static 目录被包含（现有 `COPY src/ src/` 已覆盖，无需改动；若 `.dockerignore` 排除了 html 则调整）。

`docker-compose.yml` 加：

```yaml
  web:
    image: fare-radar:local
    container_name: fare-radar-web
    restart: unless-stopped
    command: ["python", "-m", "fare_radar.web"]
    volumes:
      - ./docker-data/watch:/app/data:ro
      - ./config/bloggers.yaml:/app/config/bloggers.yaml:ro
    ports:
      - "127.0.0.1:8090:8090"
```

- [ ] **Step 2: 本地验证全部测试**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS（含原有测试 + 新增测试）

- [ ] **Step 3: 提交**

```bash
git add pyproject.toml Dockerfile docker-compose.yml
git commit -m "feat: wire dashboard into docker compose"
```

---

### Task 5: 端到端验证

**Files:** 无（验证任务）

- [ ] **Step 1: 安装新依赖并构建镜像**

Run: `.venv/bin/python -m pip install -q "fastapi>=0.110" "uvicorn>=0.27" && docker compose build`
Expected: 成功

- [ ] **Step 2: 启动 web 服务**

Run: `docker compose up -d web`
Expected: 容器运行，`docker compose ps` 显示 web Up

- [ ] **Step 3: API 冒烟测试**

Run: `curl -s http://127.0.0.1:8090/api/bloggers | head -c 300; echo; curl -s "http://127.0.0.1:8090/api/notes?limit=3" | head -c 500`
Expected: 返回博主列表和 3 条笔记，JSON 中**不含** `xsec_token`

- [ ] **Step 4: 页面与跳转验证**

Run: `curl -s http://127.0.0.1:8090/ | grep -o '<title>[^<]*</title>'` 和 `curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:8090/go/$(docker compose exec -T fare-radar python -c "import sqlite3;print(sqlite3.connect('data/state.sqlite3').execute('select note_id from notes limit 1').fetchone()[0])")"`
Expected: 标题为「fare-radar 数据看板」，跳转返回 302

- [ ] **Step 5: 确认仅本机可访问**

Run: `ss -tlnp | grep 8090`
Expected: 监听地址为 `127.0.0.1:8090`

- [ ] **Step 6: 更新 README**

在 README 加一节「数据看板」：访问 `http://127.0.0.1:8090`，启动命令 `docker compose up -d web`，说明筛选功能和 30 秒自动刷新。提交。
