# LLM 调用明细看板 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在看板上展示每次 LLM 广告判断的明细（时间、标题、结果），可翻页。

**Architecture:** SQLite 新增 `llm_calls` 表由 fare-radar 写入，`is_ad` 加可选 `store` 参数并在三种结果后落库；web 容器只读同一个库，新增分页 API；前端加折叠表格，复用现有的 fmtDate/esc/定时刷新。

**Tech Stack:** Python 3.12、SQLite、FastAPI、原生 HTML/JS、pytest

**Spec:** `docs/superpowers/specs/2026-12-14-llm-call-dashboard-design.md`

## Global Constraints

- web 容器只读数据库，绝不写入或建表；表由 fare-radar 的 `Store.initialize()` 创建。
- `is_ad(..., store=None)` 默认不写库，现有测试不受影响。
- 写库失败只打 warning，绝不影响广告判断结果或推送。
- API 的 `limit` 上限 100，默认 20；旧库缺表返回空结果，不报错。
- 前端所有文本用 `esc()` 转义；时间固定 Asia/Shanghai。
- 自动刷新保留折叠状态和页码。

## Review Focus

- 旧库（无 llm_calls 表）→ API 返回空，不 500（Task 3 测试覆盖）
- 写库失败 → 判断结果不受影响（Task 1 测试覆盖）
- 每次判断恰好写一条（YES/NO/ERROR 各一条，不多不少）（Task 1 测试覆盖）
- 前端翻页后自动刷新不跳回第一页（Task 4 浏览器验证覆盖）
- 标题含 HTML 标签 → 页面不执行（Task 4 代码用 esc 覆盖）

---

### Task 1: `llm_calls` 表与写入

**Files:**
- Modify: `src/fare_radar/store.py`（建表 + `record_llm_call`）
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: `Note`（`note_id`, `title`）
- Produces: `Store.record_llm_call(note: Note, verdict: str) -> None`

- [ ] **Step 1: 写失败测试**

```python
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


def test_initialize_creates_llm_calls_table(tmp_path):
    s = Store(tmp_path / "s.db")
    s.initialize()
    with sqlite3.connect(s.db_path) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(llm_calls)").fetchall()}
    assert cols >= {"id", "note_id", "title", "verdict", "created_at"}
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_store.py -k llm_call -v`
Expected: FAIL，`AttributeError: 'Store' object has no attribute 'record_llm_call'`

- [ ] **Step 3: 实现建表与方法**

在 `Store.initialize()` 的 `ALTER TABLE` 之后加：

```sql
CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id TEXT NOT NULL,
  title TEXT NOT NULL,
  verdict TEXT NOT NULL,
  created_at TEXT NOT NULL
)
CREATE INDEX IF NOT EXISTS idx_llm_calls_created ON llm_calls(created_at DESC)
```

新增 `record_llm_call(self, note: Note, verdict: str) -> None`：用 `_connect()`，插入一行，`created_at = datetime.now(timezone.utc).isoformat()`。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_store.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/store.py tests/test_store.py
git commit -m "feat: llm_calls table and recording"
```

---

### Task 2: `is_ad` 写入与 watcher 透传

**Files:**
- Modify: `src/fare_radar/ad_filter.py`（加 store 参数 + 写库）
- Modify: `src/fare_radar/watcher.py`（`_filter_ads` 加 store 参数并透传）
- Test: `tests/test_ad_filter.py`

**Interfaces:**
- Consumes: Task 1 的 `Store.record_llm_call`
- Produces: `is_ad(note, settings, client=None, store=None) -> bool`；`_filter_ads(..., store)` 透传

- [ ] **Step 1: 写失败测试**

```python
class RecordingStore:
    def __init__(self):
        self.calls = []
    def record_llm_call(self, note, verdict):
        self.calls.append((note.note_id, verdict))


def test_is_ad_records_yes(note, settings):
    store = RecordingStore()
    assert is_ad(note, settings, FakeClient(response_with("YES")), store) is True
    assert store.calls == [(note.note_id, "YES")]


def test_is_ad_records_no(note, settings):
    store = RecordingStore()
    assert is_ad(note, settings, FakeClient(response_with("NO")), store) is False
    assert store.calls == [(note.note_id, "NO")]


def test_is_ad_records_error(note, settings):
    store = RecordingStore()
    assert is_ad(note, settings, FakeClient(exc=httpx.TimeoutException("t")), store) is False
    assert store.calls == [(note.note_id, "ERROR")]


def test_store_failure_does_not_affect_verdict(note, settings):
    class Broken:
        def record_llm_call(self, note, verdict):
            raise RuntimeError("db down")
    assert is_ad(note, settings, FakeClient(response_with("YES")), Broken()) is True


def test_no_store_skips_recording(note, settings):
    assert is_ad(note, settings, FakeClient(response_with("YES"))) is True
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_ad_filter.py -k records -v`
Expected: FAIL，`is_ad() takes 3 positional arguments but 4 were given`

- [ ] **Step 3: 修改 `is_ad` 签名与写库逻辑**

`def is_ad(note: Note, settings: Settings, client=None, store=None) -> bool`。

提取 verdict 计算：成功时 `verdict = "YES" if ... else "NO"`，异常时 `verdict = "ERROR"`。两条路径都在返回前调用一个内部 helper：

```python
def _record(store, note, verdict):
    if store is None:
        return
    try:
        store.record_llm_call(note, verdict)
    except Exception as exc:
        log.warning("record llm call failed for %s: %s", note.note_id, exc)
```

- [ ] **Step 4: 修改 `watcher.py` 透传**

`_filter_ads` 签名加 `store` 参数（放在 `client` 之后），`is_ad(current, settings, client, store)` 调用处传入。`run_once` 调 `_filter_ads` 时把已有 `store` 传进去。

- [ ] **Step 5: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS（现有测试用默认 store=None，行为不变）

- [ ] **Step 6: 提交**

```bash
git add src/fare_radar/ad_filter.py src/fare_radar/watcher.py tests/test_ad_filter.py
git commit -m "feat: record LLM verdicts into store"
```

---

### Task 3: API 端点

**Files:**
- Modify: `src/fare_radar/web.py`
- Test: `tests/test_web_api.py`

**Interfaces:**
- Consumes: `llm_calls` 表（Task 1）
- Produces: `GET /api/llm-calls?limit=&offset=` → `{"total": int, "calls": [{"note_id","title","verdict","created_at"}]}`

- [ ] **Step 1: 写失败测试**

```python
def test_llm_calls_empty_on_old_db(populated_db):
    # populated_db 的库由 Store.initialize() 建表，先删掉模拟旧库
    import sqlite3
    with sqlite3.connect(str(app.state.db_path)) as c:
        c.execute("DROP TABLE IF EXISTS llm_calls")
    r = populated_db.get("/api/llm-calls")
    assert r.status_code == 200
    assert r.json() == {"total": 0, "calls": []}


def test_llm_calls_pagination(populated_db):
    import sqlite3
    with sqlite3.connect(str(app.state.db_path)) as c:
        c.execute("CREATE TABLE IF NOT EXISTS llm_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                  "note_id TEXT, title TEXT, verdict TEXT, created_at TEXT)")
        for i in range(5):
            c.execute("INSERT INTO llm_calls (note_id,title,verdict,created_at) VALUES (?,?,?,?)",
                      (f"n{i}", f"标题{i}", "YES", f"2026-12-14T0{i}:00:00+00:00"))
    r = populated_db.get("/api/llm-calls", params={"limit": 2, "offset": 0})
    body = r.json()
    assert body["total"] == 5
    assert len(body["calls"]) == 2
    assert body["calls"][0]["title"] == "标题4"  # 按时间倒序
    assert populated_db.get("/api/llm-calls", params={"limit": 2, "offset": 2}).json()["calls"][0]["title"] == "标题2"
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_web_api.py -k llm_calls -v`
Expected: FAIL，404

- [ ] **Step 3: 实现端点**

在 `web.py` 的 `/api/travel-dates` 之后加：

```python
@app.get("/api/llm-calls")
def api_llm_calls(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
```

逻辑：`_ready()` 守卫；`sqlite3.connect`；先 `SELECT 1 FROM sqlite_master WHERE type='table' AND name='llm_calls'`，无表返回 `{"total": 0, "calls": []}`；有表则 `SELECT COUNT(*)` 取 total，`SELECT note_id,title,verdict,created_at FROM llm_calls ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?` 取 rows，组装 dict 列表返回。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/web.py tests/test_web_api.py
git commit -m "feat: llm calls API endpoint"
```

---

### Task 4: 前端明细区块

**Files:**
- Modify: `src/fare_radar/static/index.html`

无单测（纯前端渲染）；按既有惯例用浏览器验证。

- [ ] **Step 1: 加 CSS**

在 `.empty` 规则后加：

```css
  .llm-panel { background: var(--card); border: 1px solid var(--border); border-radius: 10px; margin-bottom: 16px; }
  .llm-head { padding: 12px 16px; cursor: pointer; font-size: 14px; font-weight: 550; }
  .llm-body { border-top: 1px solid var(--border); padding: 8px 16px 14px; }
  .llm-body[hidden] { display: none; }
  .llm-row { display: grid; grid-template-columns: 130px 1fr 56px; gap: 10px; padding: 7px 0; font-size: 13px; border-bottom: 1px solid var(--border); }
  .llm-row:last-child { border-bottom: none; }
  .llm-verdict { text-align: right; font-weight: 550; }
  .llm-verdict.yes { color: #dc2626; }
  .llm-verdict.no { color: #16a34a; }
  .llm-verdict.error { color: var(--muted); }
  .llm-pager { display: flex; gap: 10px; align-items: center; justify-content: center; margin-top: 12px; font-size: 13px; color: var(--muted); }
```

移动端 `@media` 里加 `.llm-row { grid-template-columns: 1fr 56px; } .llm-row .llm-time { grid-column: 1 / -1; color: var(--muted); font-size: 12px; }`。

- [ ] **Step 2: 加 HTML**

在 `<div class="count" id="count"></div>` 之前插入：

```html
  <div class="llm-panel">
    <div class="llm-head" id="llm-head">LLM 判断记录 <span id="llm-total"></span> <span id="llm-arrow">▼</span></div>
    <div class="llm-body" id="llm-body" hidden>
      <div id="llm-rows"></div>
      <div class="llm-pager">
        <button id="llm-prev">上一页</button>
        <span id="llm-page">1 / 1</span>
        <button id="llm-next">下一页</button>
      </div>
    </div>
  </div>
```

- [ ] **Step 3: 加 JS**

新增状态 `let llmOffset = 0; const llmSize = 20;` 和函数：

```javascript
async function loadLlmCalls() {
  const r = await fetch(`/api/llm-calls?limit=${llmSize}&offset=${llmOffset}`);
  if (!r.ok) throw new Error('HTTP ' + r.status);
  const data = await r.json();
  $('llm-total').textContent = `（共 ${data.total} 次）`;
  $('llm-rows').innerHTML = '';
  if (!data.calls.length) {
    $('llm-rows').innerHTML = '<div class="empty" style="padding:20px 0">暂无记录</div>';
  }
  data.calls.forEach((c) => {
    const row = document.createElement('div');
    row.className = 'llm-row';
    const label = c.verdict === 'YES' ? '广告' : c.verdict === 'NO' ? '普通' : '失败';
    const cls = c.verdict === 'YES' ? 'yes' : c.verdict === 'NO' ? 'no' : 'error';
    row.innerHTML =
      `<span class="llm-time">${esc(fmtDate(c.created_at))}</span>` +
      `<span>${esc(c.title)}</span>` +
      `<span class="llm-verdict ${cls}">${label}</span>`;
    $('llm-rows').appendChild(row);
  });
  const pages = Math.max(1, Math.ceil(data.total / llmSize));
  const cur = Math.floor(llmOffset / llmSize) + 1;
  $('llm-page').textContent = `${cur} / ${pages}`;
  $('llm-prev').disabled = cur <= 1;
  $('llm-next').disabled = cur >= pages;
}
```

事件监听：

```javascript
$('llm-head').addEventListener('click', () => {
  const body = $('llm-body');
  body.hidden = !body.hidden;
  $('llm-arrow').textContent = body.hidden ? '▼' : '▲';
  if (!body.hidden) loadLlmCalls().catch((e) => { $('llm-rows').textContent = '加载失败：' + e.message; });
});
$('llm-prev').addEventListener('click', () => { llmOffset = Math.max(0, llmOffset - llmSize); loadLlmCalls(); });
$('llm-next').addEventListener('click', () => { llmOffset += llmSize; loadLlmCalls(); });
```

在 `load()`（30 秒自动刷新）里，仅当 `!$('llm-body').hidden` 时追加 `await loadLlmCalls()`——这样折叠状态和页码都保留。

- [ ] **Step 4: 浏览器验证**

重建镜像并重启 web，打开页面：
- 展开「LLM 判断记录」，确认表格出现记录（刚测过一次 `YES`）
- 点「下一页」确认翻页
- 等 30 秒自动刷新，确认页码和展开状态保留
- 标题注入 `<script>` 不执行（可用 API 造一条测试数据后清理）

Expected: 全部正常

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/static/index.html
git commit -m "feat: LLM call records panel in dashboard"
```

---

### Task 5: 端到端与文档

**Files:**
- Modify: `README.md`（看板章节补一句）
- 提交设计文档与计划

- [ ] **Step 1: README 补充**

在「数据看板」一节加一句：看板底部有「LLM 判断记录」折叠区，展示每次广告判断的时间、标题和结果，可翻页；只记录启用广告过滤后的调用。

- [ ] **Step 2: 全量测试与提交**

```bash
.venv/bin/python -m pytest tests/ -q
git add README.md docs/superpowers/specs/2026-12-14-llm-call-dashboard-design.md docs/superpowers/plans/2026-12-14-llm-call-dashboard.md
git commit -m "docs: LLM call dashboard design and plan"
```

Expected: 全部测试通过，工作区干净
