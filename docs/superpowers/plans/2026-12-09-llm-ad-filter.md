# LLM 广告过滤 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 推送前用 WorkBuddy2API 的 LLM 判断笔记是否为 App 推广广告，是广告则跳过推送但仍入库，失败一律不误杀。

**Architecture:** 新增独立的 `ad_filter.py` 封装单次 LLM 调用，`Settings` 存三个带默认值的配置项（默认禁用），`watcher.run_once` 在推送子集确定后补抓缺失正文并过滤。全程不改库结构，不写死 API key。

**Tech Stack:** Python 3.12、httpx（已有依赖）、pytest、Docker Compose、WorkBuddy2API（OpenAI 兼容，`cn:glm-5.3-flash`）

**Spec:** `docs/superpowers/specs/2026-12-09-llm-ad-filter-design.md`

## Global Constraints

- 模型固定 `cn:glm-5.3-flash`；API key 只从 `FR_LLM_API_KEY` 环境变量读，不写入任何仓库文件。
- `Settings` 是 frozen dataclass，测试里多处直接构造 —— 新增字段必须有默认值，且追加在现有字段之后。
- 默认 `FR_LLM_ENDPOINT=""` 时完全跳过 LLM，行为与现在一致。
- 不误杀：任何异常、超时、非 `YES` 响应都视为非广告。
- 只判断推送子集；被过滤的笔记照常入库、照常在看板显示。
- 每次 LLM 调用超时 5 秒，失败只打 warning 日志，不抛异常、不阻断推送。

## Review Focus

- LLM 返回 `yes`/`YES.`/`是的` 等非严格 `YES` 文本 → 只有去掉首尾空白后全大写得等于 `YES` 才算广告，其余都推送（Task 1 测试覆盖）
- 网络异常/超时 → 推送，且打 warning 而不是崩溃（Task 1 测试覆盖）
- `llm_endpoint` 为空 → 一次请求都不发（Task 1 + Task 3 测试覆盖）
- 广告帖标题无节假日、`context` 为空 → 补抓正文后仍能判断，补抓结果同步入库（Task 3 测试覆盖）
- API key 不能出现在日志、异常信息、请求 URL 里（Task 1 + Task 4 验证覆盖）

---

### Task 1: `ad_filter.py` 与判定逻辑

**Files:**
- Create: `src/fare_radar/ad_filter.py`
- Create: `tests/test_ad_filter.py`

**Interfaces:**
- Consumes: `Note`（`title`, `context`）、`Settings`（`llm_endpoint`, `llm_model`, `llm_api_key`）
- Produces: `is_ad(note: Note, settings: Settings, client=None) -> bool`；`client` 是带 `.post()` 的 httpx 兼容对象，默认 `httpx.Client()`

- [ ] **Step 1: 写失败测试**

```python
import httpx
import pytest

from fare_radar.ad_filter import is_ad
from fare_radar.config import Blogger, Settings
from fare_radar.models import Note


@pytest.fixture
def settings():
    return Settings(
        bloggers=[Blogger("h", "4304988717" + "0" * 12, "n", "tok")],
        interval_seconds=1800, webhook_platform="wecom", webhook_url="https://h",
        webhook_secret=None, db_path=None,
        llm_endpoint="http://llm/v1", llm_model="cn:glm-5.3-flash", llm_api_key="sk-test",
    )


@pytest.fixture
def note():
    return Note("609a42f4000000000100956b", "4304988717" + "0" * 12,
                "五一机票", "tok", "下载携程App立减100")


class FakeClient:
    def __init__(self, response=None, exc=None):
        self.response, self.exc, self.calls = response, exc, []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.exc:
            raise self.exc
        return self.response


def response_with(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_yes_returns_true(note, settings):
    client = FakeClient(response_with("YES"))
    assert is_ad(note, settings, client) is True


def test_no_returns_false(note, settings):
    client = FakeClient(response_with("NO"))
    assert is_ad(note, settings, client) is False


def test_lowercase_yes_returns_true(note, settings):
    client = FakeClient(response_with(" yes \n"))
    assert is_ad(note, settings, client) is True


def test_verbose_answer_does_not_filter(note, settings):
    client = FakeClient(response_with("YES. 这条是广告"))
    assert is_ad(note, settings, client) is False


def test_api_error_does_not_filter(note, settings):
    client = FakeClient(exc=httpx.TimeoutException("timeout"))
    assert is_ad(note, settings, client) is False


def test_empty_context_still_calls_llm(note, settings):
    client = FakeClient(response_with("NO"))
    blank = Note(note.note_id, note.blogger_user_id, note.title, note.xsec_token, "")
    assert is_ad(blank, settings, client) is False
    assert len(client.calls) == 1


def test_request_shape(note, settings):
    client = FakeClient(response_with("NO"))
    is_ad(note, settings, client)
    url, kwargs = client.calls[0]
    assert url == "http://llm/v1/chat/completions"
    assert kwargs["headers"]["Authorization"] == "Bearer sk-test"
    assert kwargs["json"]["model"] == "cn:glm-5.3-flash"
    assert kwargs["json"]["max_tokens"] == 20
    assert kwargs["timeout"] == 5.0
    system = kwargs["json"]["messages"][0]["content"]
    user = kwargs["json"]["messages"][1]["content"]
    assert "只回答 YES 或 NO" in system
    assert "标题：五一机票" in user
    assert "下载携程App立减100" in user


def test_no_api_key_sends_no_auth_header(note, settings):
    no_key = Settings(**{**settings.__dict__, "llm_api_key": None})
    client = FakeClient(response_with("NO"))
    is_ad(note, no_key, client)
    assert "Authorization" not in client.calls[0][1]["headers"]
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_ad_filter.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'fare_radar.ad_filter'`

- [ ] **Step 3: 实现 `src/fare_radar/ad_filter.py`**

System prompt 用设计文档原文（以「只回答 YES 或 NO。拿不准时回答 NO。」结尾）。用 `httpx.Client()` 作为默认 client。**每次** `.post()` 调用都带 `timeout=5.0` 参数（注入的假 client 也收到这个参数）。把 `settings.llm_endpoint.rstrip("/") + "/chat/completions"` 作为 URL，headers 用 `{"Content-Type": "application/json"}`，key 非空时加 `Authorization`。解析 `response.json()["choices"][0]["message"]["content"]`，`strip().upper() == "YES"` 返回 True。捕获 `Exception`（含 JSON 解析失败、缺少字段、网络异常），打 warning 并返回 False，日志里不打印 key 或完整请求体。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_ad_filter.py -v`
Expected: PASS（8 个测试）

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/ad_filter.py tests/test_ad_filter.py
git commit -m "feat: LLM ad detection helper"
```

---

### Task 2: 配置项与容器环境变量

**Files:**
- Modify: `src/fare_radar/config.py`（`Settings` 字段 + `load_settings` 返回）
- Modify: `docker-compose.yml`（`fare-radar` 服务的 environment 与 extra_hosts）
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: Task 1 的 `Settings` 三个字段（已在 Task 1 的测试中使用）
- Produces: `load_settings` 从 env 读取 `FR_LLM_ENDPOINT` / `FR_LLM_MODEL` / `FR_LLM_API_KEY`

- [ ] **Step 1: 写失败测试**

```python
def test_llm_settings_from_env(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )
    s = load_settings(tmp_path, {
        "FR_LLM_ENDPOINT": "http://host.docker.internal:7863/v1",
        "FR_LLM_MODEL": "cn:glm-5.3-flash",
        "FR_LLM_API_KEY": "sk-test",
    })
    assert s.llm_endpoint == "http://host.docker.internal:7863/v1"
    assert s.llm_model == "cn:glm-5.3-flash"
    assert s.llm_api_key == "sk-test"


def test_llm_settings_defaults(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )
    s = load_settings(tmp_path, {})
    assert s.llm_endpoint == ""
    assert s.llm_model == "cn:glm-5.3-flash"
    assert s.llm_api_key is None
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_config.py -k llm -v`
Expected: FAIL，`AttributeError: 'Settings' object has no attribute 'llm_endpoint'`

- [ ] **Step 3: 给 `Settings` 追加三个带默认值的字段**

在 `timezone: str = "Asia/Shanghai"` 之后追加：`llm_endpoint: str = ""`、`llm_model: str = "cn:glm-5.3-flash"`、`llm_api_key: str | None = None`。在 `load_settings` 的 `Settings(...)` 构造末尾传入三个 env 值；`llm_api_key` 用 `env.get("FR_LLM_API_KEY") or None`。

- [ ] **Step 4: 修改 `docker-compose.yml`**

在 `fare-radar` 服务的 environment 末尾加三行（`FR_LLM_ENDPOINT: ${FR_LLM_ENDPOINT:-}`、`FR_LLM_MODEL: ${FR_LLM_MODEL:-cn:glm-5.3-flash}`、`FR_LLM_API_KEY: ${FR_LLM_API_KEY:-}`），并在 volumes 前加 `extra_hosts: ["host.docker.internal:host-gateway"]`。

- [ ] **Step 5: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS，全部测试通过（新增字段有默认值，现有直接构造 `Settings` 的测试不受影响）

- [ ] **Step 6: 提交**

```bash
git add src/fare_radar/config.py docker-compose.yml tests/test_config.py
git commit -m "feat: configure LLM endpoint via environment"
```

---

### Task 3: watcher 集成与补抓正文

**Files:**
- Modify: `src/fare_radar/watcher.py`（新增 `_filter_ads`，修改 `run_once` 签名）
- Test: `tests/test_watcher_ad.py`

**Interfaces:**
- Consumes: `is_ad(note, settings, client)`（Task 1）、`Settings.llm_endpoint`（Task 2）
- Produces: `run_once(..., llm_client=None)` 新增一个末尾可选参数；`_filter_ads(flight_notes, source, settings, enriched, client) -> tuple[list[Note], list[Note]]`

- [ ] **Step 1: 写失败测试**

```python
import re
import httpx
import pytest

from fare_radar.ad_filter import is_ad
from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.watcher import run_once


def note(nid, title, context=""):
    return Note(nid, "4304988717" + "0" * 12, title, "tok", context)


class AdsClient:
    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def post(self, url, **kwargs):
        self.calls += 1
        return httpx.Response(200, json={
            "choices": [{"message": {"content": self.answer}}]})


def settings(endpoint):
    return Settings(
        bloggers=[Blogger("X", "4304988717" + "0" * 12, "博主A", "tok")],
        interval_seconds=1800, webhook_platform="wecom", webhook_url="https://h",
        webhook_secret=None, db_path=None,
        llm_endpoint=endpoint, llm_model="cn:glm-5.3-flash", llm_api_key="sk-test",
    )


class Source:
    def __init__(self, notes, detail="下载携程App立减100"):
        self.notes, self.detail, self.detail_calls = notes, detail, 0

    def check_login(self):
        return True

    def list_notes(self, blogger):
        return list(self.notes)

    def refresh_token(self, blogger):
        return None

    def get_note_detail(self, note):
        self.detail_calls += 1
        return self.detail


@pytest.fixture
def store(tmp_path):
    from fare_radar.store import Store
    s = Store(tmp_path / "state.sqlite3")
    s.initialize()
    s.mark_blogger_seen("4304988717" + "0" * 12, [])
    return s


def notifier():
    class N:
        def __init__(self):
            self.messages = []

        def send(self, title, lines):
            self.messages.append((title, lines))

        def send_notes(self, title, cards, names):
            self.messages.append((title, cards))

    return N()


def test_ad_note_is_not_pushed(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    n = notifier()
    result = run_once(settings("http://llm/v1"), src, store, n,
                      sleep=lambda _: None, llm_client=AdsClient("YES"))
    assert result.new_count == 0
    assert n.messages == []


def test_non_ad_note_is_pushed(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    n = notifier()
    result = run_once(settings("http://llm/v1"), src, store, n,
                      sleep=lambda _: None, llm_client=AdsClient("NO"))
    assert result.new_count == 1
    assert n.messages


def test_disabled_llm_does_not_call(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    client = AdsClient("YES")
    run_once(settings(""), src, store, notifier(),
             sleep=lambda _: None, llm_client=client)
    assert client.calls == 0


def test_empty_context_is_fetched_and_saved(store):
    src = Source([note("609a42f4000000000100956b", "五一机票 上海往返日本")],
                 detail="下载携程App立减100 #机票 #旅行 #优惠")
    run_once(settings("http://llm/v1"), src, store, notifier(),
             sleep=lambda _: None, llm_client=AdsClient("NO"))
    assert src.detail_calls == 1
    from fare_radar.store import Store
    import sqlite3
    with sqlite3.connect(store.db_path) as c:
        saved = c.execute("SELECT context FROM notes WHERE note_id=?",
                          ("609a42f4000000000100956b",)).fetchone()[0]
    assert "下载携程App立减100" in saved
    assert "#机票" not in saved


def test_detail_failure_pushes(store):
    class BrokenSource(Source):
        def get_note_detail(self, note):
            raise RuntimeError("detail down")

    src = BrokenSource([note("609a42f4000000000100956b", "五一机票 上海往返日本")])
    n = notifier()
    result = run_once(settings("http://llm/v1"), src, store, n,
                      sleep=lambda _: None, llm_client=AdsClient("YES"))
    assert result.new_count == 1
    assert n.messages
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_watcher_ad.py -v`
Expected: FAIL，`run_once() got an unexpected keyword argument 'llm_client'`

- [ ] **Step 3: 实现 `_filter_ads` 并接入 `run_once`**

在 `watcher.py` 新增 `_filter_ads(flight_notes, source, settings, enriched, client)`：遍历 `flight_notes`，context 为空时调 `source.get_note_detail(note)`，用 `re.sub(r"#[^#\n]+#", "", desc)` 去标签，`replace(note, context=clean)`；捕获异常时保留原 note 不判断；把替换后的 note 同步回 `enriched` 中同 `note_id` 的元素。对每条有 context 的笔记调用 `is_ad(note, settings, client)`，返回 `(保留列表, 更新后的 enriched)`。

`run_once` 签名末尾加 `llm_client=None`；在 `flight_notes` 确定后、推送前插入：

```python
if settings.llm_endpoint and flight_notes:
    flight_notes, enriched = _filter_ads(
        flight_notes, source, settings, enriched, llm_client)
```

后续 `build_cards` / `store.commit_notes(enriched)` 用过滤后的列表。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS，全部测试通过

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/watcher.py tests/test_watcher_ad.py
git commit -m "feat: filter ads before notification"
```

---

### Task 4: 真实接口验证与文档

**Files:**
- Modify: `README.md`（新增广告过滤说明）
- 提交设计和计划文档

**Interfaces:**
- Consumes: Task 1–3 的全部产物

- [ ] **Step 1: 用真实接口验证判定**

用环境变量传入 key（**不要把 key 写进命令、代码或文档**）：

```bash
export FR_LLM_API_KEY='<从用户处取得，不要提交>'
.venv/bin/python -c "
import os
from fare_radar.ad_filter import is_ad
from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
s = Settings(bloggers=[Blogger('h','430498871700000000000000','n','t')],
             interval_seconds=1800, webhook_platform='wecom', webhook_url='h',
             webhook_secret=None, db_path=None, llm_endpoint='http://127.0.0.1:7863/v1',
             llm_model='cn:glm-5.3-flash', llm_api_key=os.environ['FR_LLM_API_KEY'])
n = Note('609a42f4000000000100956b','430498871700000000000000','五一机票','t','下载携程App立减100')
print('ad:', is_ad(n, s))
print('normal:', is_ad(Note(n.note_id,n.blogger_user_id,'上海往返日本2600','t','我在某程上看到的价格，纯票价分享'), s))
"
unset FR_LLM_API_KEY
```

Expected: `ad: True`、`normal: False`

- [ ] **Step 2: 更新 README**

在「数据看板」一节前新增「广告过滤」小节：默认关闭；启用方式（`FR_LLM_ENDPOINT`、`FR_LLM_API_KEY`、`FR_LLM_MODEL`）；只过滤推送、广告仍入库；失败不误杀。

- [ ] **Step 3: 全量测试与提交**

```bash
.venv/bin/python -m pytest tests/ -q
git add README.md docs/superpowers/specs/2026-12-09-llm-ad-filter-design.md docs/superpowers/plans/2026-12-09-llm-ad-filter.md
git commit -m "docs: LLM ad filter design, plan and usage"
```

Expected: 全部测试通过，仓库无未提交改动（key 不出现在 git 记录里）
