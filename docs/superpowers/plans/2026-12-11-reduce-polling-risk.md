# 降低风控风险 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 通过博主分层轮询、失败指数退避和轮间隔随机抖动，把 MCP 请求量降到现在的约 40%，同时打破固定节奏。

**Architecture:** 新增 `pacing.py` 负责分层判定、跳过决策和退避状态；`watcher.run_once` 接受可选 `Pacing` 参数，传入时启用分层与单次拉取，`None` 时保持旧行为；`cli` 主循环维护 `Pacing` 并计算带抖动和退避的间隔。全程不改表结构，退避状态只在内存。

**Tech Stack:** Python 3.12、pytest、SQLite、Docker Compose

**Spec:** `docs/superpowers/specs/2026-12-11-reduce-polling-risk-design.md`

## Global Constraints

- `Settings` 是 frozen dataclass，新增字段必须带默认值并追加在末尾。
- `run_once(..., pacing=None)` 时行为与现在**完全一致**（全部博主、重试 3 次、token 刷新补拉）—— 所有现有测试都走这条路。
- pacing 模式下拉取用 `attempts=1` 且**不调用** `source.refresh_token` —— token 失效当轮漏采，不补拉。
- 分层比例固定 60/40（前 60% 高频），无历史数据的博主归高频。
- `global_pause()` 返回**额外增量**，CLI 公式为 `base + jitter + pause`。
- 退避状态不入库，进程重启清零。
- `--once` 模式不启用 pacing。

## Review Focus

- 新博主（库里无 note_id）→ 必须归高频，不能因为没数据被跳过（Task 1 测试覆盖）
- 低频博主分散在不同轮次 → 不能某一轮突然全跳过导致漏采（Task 1 测试覆盖）
- pacing 模式下 token 失效 → 不调 `refresh_token`，不产生 `search_feeds` 请求（Task 2 测试覆盖）
- 本轮扫描数为 0（全被分层跳过）→ 不算全局失败，不触发退避（Task 2 测试覆盖）
- 抖动下限 → 无论配置多小，轮间隔不小于 60 秒（Task 3 测试覆盖）

---

### Task 1: `pacing.py` 分层与跳过逻辑

**Files:**
- Create: `src/fare_radar/pacing.py`
- Create: `tests/test_pacing.py`

**Interfaces:**
- Consumes: `Store.db_path`（已有属性）、`published_at_from_note_id`（`models.py`）
- Produces: `assign_tiers(store: Store, blogger_ids: list[str], now: datetime) -> dict[str, str]`（值 `"high"`/`"low"`）；`should_skip(blogger_id: str, tier: str, round_index: int, low_every: int) -> bool`

- [ ] **Step 1: 写失败测试**

```python
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from fare_radar.pacing import assign_tiers, should_skip
from fare_radar.store import Store

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 11, tzinfo=TZ)


def _note_id(days_ago: int) -> str:
    ts = int((NOW - timedelta(days=days_ago)).timestamp())
    return f"{ts:08x}" + "0" * 16


def _seed(store: Store, uid: str, count: int) -> None:
    with sqlite3.connect(store.db_path) as c:
        c.execute("INSERT OR IGNORE INTO bloggers (user_id) VALUES (?)", (uid,))
        for i in range(count):
            c.execute(
                "INSERT OR IGNORE INTO notes "
                "(note_id, blogger_user_id, title, xsec_token, first_seen_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (_note_id(i), uid, "t", "tok", ""),
            )


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s.db")
    s.initialize()
    return s


def test_assign_tiers_splits_60_40(store):
    ids = [f"{i:024x}" for i in range(10)]
    for i, uid in enumerate(ids):
        _seed(store, uid, 100 - i * 10)
    tiers = assign_tiers(store, ids, NOW)
    assert sum(t == "high" for t in tiers.values()) == 6
    assert sum(t == "low" for t in tiers.values()) == 4
    assert tiers[ids[0]] == "high"
    assert tiers[ids[-1]] == "low"


def test_new_blogger_defaults_to_high(store):
    tiers = assign_tiers(store, ["f" * 24], NOW)
    assert tiers["f" * 24] == "high"


def test_low_tier_spread_across_rounds():
    ids = [f"b{i}" for i in range(8)]
    skipped = [{b for b in ids if should_skip(b, "low", r, 3)} for r in range(3)]
    assert all(2 <= len(s) <= 3 for s in skipped)
    assert sum(1 for r in range(3) if should_skip("b0", "low", r, 3)) == 1


def test_high_tier_never_skipped():
    assert all(not should_skip("any", "high", r, 3) for r in range(10))
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_pacing.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'fare_radar.pacing'`

- [ ] **Step 3: 实现 `pacing.py` 的 `assign_tiers` 与 `should_skip`**

`assign_tiers`：对每个 blogger_id 查 `SELECT note_id FROM notes WHERE blogger_user_id=?`，用 `published_at_from_note_id` 解析，统计 `now - 30天` 内的数量；按数量降序排序，取前 `ceil(len*0.6)` 个标 `high`，其余 `low`；数量为 0 的博主（含库里查不到的）一律 `high`。用 `sqlite3.connect(store.db_path)` 直连，不动 `Store` 的公开方法。

`should_skip`：`tier != "low"` 返回 False；否则用博主 id 的稳定哈希 `hash(blogger_id) % low_every` 算 offset（Python 的 `hash()` 进程内稳定即可），`round_index % low_every == offset` 时返回 True。`low_every <= 1` 时永远 False。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_pacing.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/pacing.py tests/test_pacing.py
git commit -m "feat: blogger tier assignment and skip decision"
```

---

### Task 2: `Backoff` 与 `Pacing` 容器

**Files:**
- Modify: `src/fare_radar/pacing.py`（追加 `Backoff`、`Pacing`）
- Test: `tests/test_pacing.py`

**Interfaces:**
- Consumes: Task 1 的 `assign_tiers`
- Produces: `Backoff`（`record_success(blogger_id)`、`record_failure(blogger_id)`、`skip_until(blogger_id, now) -> datetime | None`、`record_global_failure()`、`record_global_success()`、`global_pause(base_seconds) -> float`）；`Pacing` dataclass（`tiers: dict[str,str]`、`round_index: int`、`backoff: Backoff`、`skipped: set[str]`）

- [ ] **Step 1: 追加失败测试**

```python
from fare_radar.pacing import Backoff

def test_single_failure_does_not_skip():
    b = Backoff()
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    b.record_failure("u1")
    assert b.skip_until("u1", now) is None

def test_two_failures_skip_and_expire(monkeypatch):
    # 冻结 failed_at 到固定时刻，避免依赖真实时钟
    fixed = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    import fare_radar.pacing as pacing
    monkeypatch.setattr(pacing, "_utcnow", lambda: fixed)

    b = Backoff()
    b.record_failure("u1")
    b.record_failure("u1")
    assert b.skip_until("u1", fixed) == fixed + timedelta(seconds=60)
    assert b.skip_until("u1", fixed + timedelta(seconds=61)) is None  # 过期放行

def test_success_resets_failure_count():
    b = Backoff()
    now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    b.record_failure("u1")
    b.record_failure("u1")
    b.record_success("u1")
    assert b.skip_until("u1", now) is None

def test_global_pause_is_increment_not_total():
    b = Backoff()
    b.record_global_failure()
    assert b.global_pause(3600) == 3600      # base * (2^1 - 1)
    b.record_global_failure()
    assert b.global_pause(3600) == 10800     # base * (2^2 - 1)
    b.record_global_success()
    assert b.global_pause(3600) == 0

def test_global_pause_capped_at_4_hours():
    b = Backoff()
    for _ in range(10):
        b.record_global_failure()
    assert b.global_pause(3600) == 4 * 3600
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_pacing.py -k backoff or global or failure -v`
Expected: FAIL，`ImportError: cannot import name 'Backoff'`

- [ ] **Step 3: 实现 `Backoff` 与 `Pacing`**

`Backoff` 内部：`failures: dict[str,int]`（id→连续失败数）、`failed_at: dict[str,datetime]`（最近失败时刻）、`global_failures: int`。模块级定义 `_utcnow() -> datetime` 返回 `datetime.now(timezone.utc)`，供测试 monkeypatch。

`record_failure(id)` 累加失败数并记录 `_utcnow()`；`record_success(id)` 删除该 id 的两个条目。`skip_until(id, now)`：失败数 < 2 返回 None；否则算出 `min(2^(n-1) * 30秒, 30分钟)`，若 `now < failed_at + 时长` 返回该到期时间，否则返回 None（过期自动放行）。

`record_global_failure()` 累加；`record_global_success()` 清零。`global_pause(base)` 返回 `min(base * (2^global_failures - 1), 4*3600)`，`global_failures=0` 时返回 0。

`Pacing` 是 `@dataclass`，四个字段：`tiers: dict[str,str]`、`round_index: int = 0`、`backoff: Backoff = field(default_factory=Backoff)`、`skipped: set[str] = field(default_factory=set)`。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_pacing.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/pacing.py tests/test_pacing.py
git commit -m "feat: failure backoff and pacing container"
```

---

### Task 3: `Settings` 与容器配置

**Files:**
- Modify: `src/fare_radar/config.py`（`Settings` 字段 + `load_settings`）
- Modify: `docker-compose.yml`（默认值 + 新变量）
- Modify: `README.md`（默认值说明）
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: Task 2 的 `Pacing`（不直接用，仅配置项供 CLI 使用）
- Produces: `Settings.low_tier_every: int = 3`、`Settings.jitter_ratio: float = 0.2`；`Settings.interval_seconds` 默认值改为 3600

- [ ] **Step 1: 写失败测试**

```python
def test_pacing_settings_from_env(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )
    s = load_settings(tmp_path, {
        "FR_LOW_TIER_EVERY": "4",
        "FR_JITTER_RATIO": "0.3",
    })
    assert s.low_tier_every == 4
    assert abs(s.jitter_ratio - 0.3) < 1e-9
    assert s.interval_seconds == 3600


def test_pacing_settings_defaults(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )
    s = load_settings(tmp_path, {})
    assert s.low_tier_every == 3
    assert abs(s.jitter_ratio - 0.2) < 1e-9
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_config.py -k pacing -v`
Expected: FAIL，`AttributeError: 'Settings' object has no attribute 'low_tier_every'`

- [ ] **Step 3: 修改 `Settings` 与 `load_settings`**

`Settings` 追加 `low_tier_every: int = 3`、`jitter_ratio: float = 0.2`；`interval_seconds` 的默认值（dataclass 字段和 `load_settings` 的 `FR_INTERVAL_SECONDS` 回退值）都改为 3600。`load_settings` 从 env 读 `FR_LOW_TIER_EVERY`（整数）和 `FR_JITTER_RATIO`（float），无效值沿用现有 `_hour`/interval 的报错风格抛 `ConfigError`。

- [ ] **Step 4: 同步部署配置**

`docker-compose.yml`：`FR_INTERVAL_SECONDS: ${FR_INTERVAL_SECONDS:-3600}`，新增 `FR_LOW_TIER_EVERY: ${FR_LOW_TIER_EVERY:-3}`、`FR_JITTER_RATIO: ${FR_JITTER_RATIO:-0.2}`。README 中 1800 改为 3600，并补充两个新变量的说明。

- [ ] **Step 5: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS（现有测试里直接构造 `Settings` 的地方不受影响，因为新字段有默认值）

- [ ] **Step 6: 提交**

```bash
git add src/fare_radar/config.py docker-compose.yml README.md tests/test_config.py
git commit -m "feat: pacing configuration and deployment defaults"
```

---

### Task 4: `run_once` 接入 pacing

**Files:**
- Modify: `src/fare_radar/watcher.py`
- Test: `tests/test_watcher_pacing.py`

**Interfaces:**
- Consumes: `Pacing`（Task 2）、`Settings.low_tier_every`（Task 3）、`assign_tiers`/`should_skip`（Task 1）
- Produces: `run_once(..., pacing: Pacing | None = None) -> RunResult`；pacing 模式下 `pacing.skipped` 记录跳过的 id，`pacing.backoff` 被更新

- [ ] **Step 1: 写失败测试**

```python
from datetime import datetime, timezone

import httpx
import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.pacing import Backoff, Pacing
from fare_radar.watcher import run_once


UID = "4304988717" + "0" * 12


def settings():
    return Settings(
        bloggers=[Blogger("h", UID, "博主A", "tok")],
        interval_seconds=3600, webhook_platform="wecom", webhook_url="https://h",
        webhook_secret=None, db_path=None,
    )


@pytest.fixture
def store(tmp_path):
    from fare_radar.store import Store
    s = Store(tmp_path / "s.db")
    s.initialize()
    s.mark_blogger_seen(UID, [])
    return s


class Source:
    def __init__(self, notes=None, fail=False, token_fail=False):
        self.notes, self.fail, self.token_fail = notes or [], fail, token_fail
        self.list_calls, self.refresh_calls = 0, 0

    def check_login(self):
        return True

    def list_notes(self, b):
        self.list_calls += 1
        if self.token_fail:
            from fare_radar.source import TokenExpiredError
            raise TokenExpiredError("token expired")
        if self.fail:
            raise RuntimeError("boom")
        return list(self.notes)

    def refresh_token(self, b):
        self.refresh_calls += 1
        return "fresh-token"

    def get_note_detail(self, note):
        return "正文"


def notifier():
    class N:
        def __init__(self):
            self.messages = []
        def send(self, t, lines):
            self.messages.append((t, lines))
        def send_notes(self, t, cards, names):
            self.messages.append((t, cards))
    return N()


def test_pacing_skips_low_tier_blogger(store):
    pacing = Pacing(tiers={UID: "low"}, round_index=0)
    src = Source()
    n = notifier()
    run_once(settings(), src, store, n, sleep=lambda _: None, pacing=pacing)
    # round_index=0 时 offset = hash(UID) % 3，是否跳过不确定；用遍历三轮确保至少跳过一次
    calls = []
    for i in range(3):
        p = Pacing(tiers={UID: "low"}, round_index=i)
        src_i = Source()
        run_once(settings(), src_i, store, n, sleep=lambda _: None, pacing=p)
        calls.append(src_i.list_calls)
    assert sum(calls) == 2  # 3 轮里 1 轮跳过


def test_pacing_does_not_refresh_token(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    src = Source(token_fail=True)
    n = notifier()
    run_once(settings(), src, store, n, sleep=lambda _: None, pacing=pacing)
    assert src.refresh_calls == 0
    assert src.list_calls == 1


def test_pacing_no_retry_on_failure(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    src = Source(fail=True)
    n = notifier()
    run_once(settings(), src, store, n, sleep=lambda _: None, pacing=pacing)
    assert src.list_calls == 1


def test_all_skipped_is_not_global_failure(store):
    pacing = Pacing(tiers={UID: "low"}, round_index=0)
    src = Source()
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert pacing.backoff.global_pause(3600) == 0


def test_all_failed_triggers_global_backoff(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    src = Source(fail=True)
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert pacing.backoff.global_pause(3600) > 0


def test_pacing_success_records_backoff_success(store):
    pacing = Pacing(tiers={UID: "high"}, round_index=0)
    pacing.backoff.record_failure(UID)
    pacing.backoff.record_failure(UID)
    src = Source()
    run_once(settings(), src, store, notifier(), sleep=lambda _: None, pacing=pacing)
    assert pacing.backoff.skip_until(UID, datetime(2026, 12, 11, tzinfo=timezone.utc)) is None
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_watcher_pacing.py -v`
Expected: FAIL，`run_once() got an unexpected keyword argument 'pacing'`

- [ ] **Step 3: 修改 `run_once`**

`run_once` 签名末尾加 `pacing: Pacing | None = None`。

pacing 模式下：
- 开头用 `assign_tiers(store, [b.user_id for b in settings.bloggers], datetime.now(TZ))` 得到 tiers（若 `pacing.tiers` 已非空则用现有的，避免重复算）
- `bloggers_to_scan` = 过滤 `should_skip(b.user_id, tiers.get(b.user_id,"high"), pacing.round_index, settings.low_tier_every)` 为 False 的博主；跳过的 id 加入 `pacing.skipped`
- 拉取用 `source.list_notes(blogger)` 直接调（pacing 模式**不走 `_list_with_token_retry`**，避免 token 刷新补拉），异常时 `pacing.backoff.record_failure(blogger.user_id)` 并计入 failed；成功时 `record_success`。`LoginExpiredError` 仍走 `_login_alert` 并立即返回。
- 本轮所有扫描博主均失败 → `pacing.backoff.record_global_failure()`；任一成功或扫描数为 0 → `record_global_success()`
- 非 pacing 模式保留原有 `fetch_with_retry` 和全局失败通知逻辑不变。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS（旧测试走 `pacing=None` 路径，行为不变）

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/watcher.py tests/test_watcher_pacing.py
git commit -m "feat: pacing integration in run_once"
```

---

### Task 5: CLI 主循环抖动与退避间隔

**Files:**
- Modify: `src/fare_radar/cli.py`
- Test: `tests/test_cli_pacing.py`

**Interfaces:**
- Consumes: `Pacing`/`Backoff`（Task 2）、`Settings.jitter_ratio`（Task 3）、`run_once(pacing=...)`（Task 4）
- Produces: `compute_sleep(base: float, jitter_ratio: float, pause: float, rng) -> float`

- [ ] **Step 1: 写失败测试**

```python
from fare_radar.cli import compute_sleep

class FixedRng:
    def __init__(self, value):
        self.value = value
    def uniform(self, a, b):
        return self.value

def test_jitter_within_bounds():
    assert compute_sleep(3600, 0.2, 0, FixedRng(0.2)) == 3600 * 1.2
    assert compute_sleep(3600, 0.2, 0, FixedRng(-0.2)) == 3600 * 0.8

def test_pause_added_as_increment():
    assert compute_sleep(3600, 0.2, 7200, FixedRng(0)) == 3600 + 7200

def test_floor_of_60_seconds():
    assert compute_sleep(60, 0.2, 0, FixedRng(-0.2)) == 60
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_cli_pacing.py -v`
Expected: FAIL，`ImportError: cannot import name 'compute_sleep'`

- [ ] **Step 3: 实现并接入主循环**

新增 `compute_sleep(base, jitter_ratio, pause, rng=random) -> float`：返回 `max(60.0, base * (1 + rng.uniform(-jitter_ratio, jitter_ratio)) + pause)`。

主循环：`pacing = Pacing(tiers={})`；每次 `run_once(..., pacing=pacing)` 后 `pacing.round_index += 1`；`sleep(compute_sleep(settings.interval_seconds, settings.jitter_ratio, pacing.backoff.global_pause(settings.interval_seconds)))`。`--once` 仍调 `run_once(...)` 不传 pacing。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/cli.py tests/test_cli_pacing.py
git commit -m "feat: jittered interval and backoff in main loop"
```

---

### Task 6: 端到端验证与文档

**Files:** 无新增代码文件；提交设计和计划文档

**Interfaces:** Consumes Task 1–5 全部产物

- [ ] **Step 1: `--once` 冒烟**

```bash
docker compose build fare-radar >/dev/null 2>&1
docker compose run --rm fare-radar python -m fare_radar.cli --once 2>&1 | tail -5
```

Expected: 正常跑完一轮，日志显示 `round done: N new notes`，无异常。

- [ ] **Step 2: 全量测试与提交**

```bash
.venv/bin/python -m pytest tests/ -q
git add docs/superpowers/specs/2026-12-11-reduce-polling-risk-design.md docs/superpowers/plans/2026-12-11-reduce-polling-risk.md
git commit -m "docs: reduce polling risk design and plan"
```

Expected: 全部测试通过，工作区干净
