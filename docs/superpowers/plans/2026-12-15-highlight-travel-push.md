# 推送中可配置地突出指定出行时间 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 通过 `FR_HIGHLIGHT_TRAVEL` 配置一个或多个出行时间，推送时把这些笔记置顶并加节日标记，留空即关闭。

**Architecture:** `Settings` 解析逗号分隔的 `YYYY-节日` 列表；`travel_date.highlighted_label` 判断笔记是否命中并返回节日名；`watcher` 用它排序置顶，`notifier` 用它加标记；两者共用同一判断，确保排序和标记一致。不改看板、不改入库。

**Tech Stack:** Python 3.12、pytest、Docker Compose

**Spec:** `docs/superpowers/specs/2026-12-15-mayday-push-design.md`

## Global Constraints

- `Settings` 是 frozen dataclass，新字段带默认值并追加在末尾。
- `FR_HIGHLIGHT_TRAVEL` 格式 `YYYY-节日`，逗号分隔；不校验格式，写错匹配不到即等于没配置。
- 配置为空 → 完全保持现有推送行为（无标记、无重排）。
- 标记格式 `🔥{节日} `，放在星级前缀之前。
- 稳定排序：命中者置顶，组内及非命中组的原有顺序不变。
- 三种平台（飞书/企业微信/钉钉）共用 `_display_title`，一处改动全覆盖。
- 不改 `star_level`、推送数量、分批大小、静默时段、看板、入库。

## Review Focus

- 配置为空或只有空白字符 → 不排序、不加标记（Task 1 + Task 4 测试覆盖）
- 时间未知的笔记（published_at 为 None）→ 不命中、不标记、不置顶（Task 2 测试覆盖）
- 配置多个值（如五一+国庆）→ 两者都置顶、各自显示对应标记（Task 2 + Task 3 测试覆盖）
- 三种平台 payload 都要能看到标记（Task 3 测试覆盖）
- 配置写错（如 `2027-不存在的节日`）→ 不报错、按原样推送（Task 2 测试覆盖）

---

### Task 1: 配置解析

**Files:**
- Modify: `src/fare_radar/config.py`
- Modify: `docker-compose.yml`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `Settings.highlight_travel: tuple[str, ...] = ()`

- [ ] **Step 1: 写失败测试**

```python
def _bloggers_yaml(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: X\n    user_id: '430498871700000000000000'\n"
        "    name: X\n    xsec_token: t\n", encoding="utf-8",
    )


def test_highlight_travel_from_env(tmp_path):
    _bloggers_yaml(tmp_path)
    s = load_settings(tmp_path, {"FR_HIGHLIGHT_TRAVEL": " 2027-五一, 2027-国庆 ,"})
    assert s.highlight_travel == ("2027-五一", "2027-国庆")


def test_highlight_travel_empty_by_default(tmp_path):
    _bloggers_yaml(tmp_path)
    assert load_settings(tmp_path, {}).highlight_travel == ()
    assert load_settings(tmp_path, {"FR_HIGHLIGHT_TRAVEL": "  ,  "}).highlight_travel == ()
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_config.py -k highlight -v`
Expected: FAIL，`AttributeError: 'Settings' object has no attribute 'highlight_travel'`

- [ ] **Step 3: 实现配置**

`Settings` 追加 `highlight_travel: tuple[str, ...] = ()`。`load_settings` 解析 `FR_HIGHLIGHT_TRAVEL`：按逗号 split、逐项 strip、过滤空串，组成 tuple 传入 Settings。不做格式校验。

`docker-compose.yml` 的 fare-radar environment 加 `FR_HIGHLIGHT_TRAVEL: ${FR_HIGHLIGHT_TRAVEL:-}`。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS（现有直接构造 Settings 的测试不受影响）

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/config.py docker-compose.yml tests/test_config.py
git commit -m "feat: configurable highlight-travel setting"
```

---

### Task 2: `highlighted_label` 判断函数

**Files:**
- Modify: `src/fare_radar/travel_date.py`
- Test: `tests/test_travel_date.py`

**Interfaces:**
- Consumes: `parse_travel_date`（同文件）、`Settings.highlight_travel`（Task 1）
- Produces: `highlighted_label(title: str, published_at: datetime | None, targets: tuple[str, ...]) -> str | None`

- [ ] **Step 1: 写失败测试**

```python
from fare_radar.travel_date import highlighted_label

NOW = datetime(2026, 12, 15, tzinfo=TZ)  # TZ 已在该测试文件定义


def test_highlighted_label_matches():
    assert highlighted_label("27年正五一上海往返美国4299", NOW, ("2027-五一",)) == "五一"
    assert highlighted_label("27年国庆意大利", NOW, ("2027-五一", "2027-国庆")) == "国庆"


def test_highlighted_label_no_match():
    assert highlighted_label("上海往返日本2600", NOW, ("2027-五一",)) is None
    assert highlighted_label("正五一上海往返美国", NOW, ("2027-国庆",)) is None


def test_highlighted_label_empty_targets():
    assert highlighted_label("正五一上海往返美国", NOW, ()) is None
    assert highlighted_label("正五一上海往返美国", NOW, ("  ",)) is None


def test_highlighted_label_unknown_time():
    assert highlighted_label("正五一上海往返美国", None, ("2027-五一",)) is None


def test_highlighted_label_typo_config():
    assert highlighted_label("正五一上海往返美国", NOW, ("2027-不存在的节日",)) is None
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_travel_date.py -k highlighted -v`
Expected: FAIL，`ImportError: cannot import name 'highlighted_label'`

- [ ] **Step 3: 实现**

`highlighted_label(title, published_at, targets)`：
- `targets` 为空返回 None
- `td = parse_travel_date(title, published_at)`，None 返回 None
- `return td.holiday if td.value in targets else None`

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/test_travel_date.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/travel_date.py tests/test_travel_date.py
git commit -m "feat: highlighted_label helper"
```

---

### Task 3: notifier 标记

**Files:**
- Modify: `src/fare_radar/notifier.py`
- Modify: `src/fare_radar/cli.py`
- Test: `tests/test_notifier_card.py`

**Interfaces:**
- Consumes: `highlighted_label`（Task 2）、`Settings.highlight_travel`（Task 1）
- Produces: `WebhookNotifier(..., highlight_travel: tuple[str, ...] = ())`；`_display_title` 从模块函数改为实例方法，接受 `note: Note` 返回带标记和星级的标题

- [ ] **Step 1: 写失败测试**

```python
from datetime import datetime
from zoneinfo import ZoneInfo
from fare_radar.models import Note

TZ = ZoneInfo("Asia/Shanghai")
MAYDAY_NOTE = Note("609a42f4" + "0" * 16, "u1", "27年正五一上海往返美国4299", "t")
NORMAL_NOTE = Note("60a00000" + "0" * 16, "u1", "上海往返日本2600", "t")


def test_feishu_payload_has_mayday_mark():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p),
                        highlight_travel=("2027-五一",))
    n.send_notes("t", [MAYDAY_NOTE, NORMAL_NOTE], {"u1": "博主"})
    text = str(posted[0])
    assert "🔥五一" in text
    assert text.index("🔥五一") < text.index("上海往返日本2600")


def test_wecom_payload_has_mayday_mark():
    posted = []
    n = WebhookNotifier("wecom", "https://h", None, lambda u, p: posted.append(p),
                        highlight_travel=("2027-五一",))
    n.send_notes("t", [MAYDAY_NOTE], {"u1": "博主"})
    assert "🔥五一" in str(posted[0])


def test_dingtalk_payload_has_mayday_mark():
    posted = []
    n = WebhookNotifier("dingtalk", "https://h", None, lambda u, p: posted.append(p),
                        highlight_travel=("2027-五一",))
    n.send_notes("t", [MAYDAY_NOTE], {"u1": "博主"})
    assert "🔥五一" in str(posted[0])


def test_no_config_no_mark():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("t", [MAYDAY_NOTE], {"u1": "博主"})
    assert "🔥" not in str(posted[0])


def test_multiple_holidays_each_marked():
    oct_note = Note("60b00000" + "0" * 16, "u1", "27年国庆意大利4400", "t")
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p),
                        highlight_travel=("2027-五一", "2027-国庆"))
    n.send_notes("t", [MAYDAY_NOTE, oct_note], {"u1": "博主"})
    text = str(posted[0])
    assert "🔥五一" in text and "🔥国庆" in text
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_notifier_card.py -k "mayday or config_no_mark or multiple_holidays" -v`
Expected: FAIL，`WebhookNotifier() got an unexpected keyword argument 'highlight_travel'`

- [ ] **Step 3: 修改 notifier.py**

- 新增 import：`from .models import Note, published_at_from_note_id` 和 `from .travel_date import highlighted_label`
- `WebhookNotifier.__init__` 末尾加参数 `highlight_travel: tuple[str, ...] = ()`，存 `self.highlight_travel`
- 把模块级 `_display_title(note)` 改为实例方法 `self._display_title(note)`：先算 `level = star_level(...)`、`prefix = "⭐" * level if level > 1 else ""`，再算 `holiday = highlighted_label(note.title, published_at_from_note_id(note.note_id), self.highlight_travel)`，`mark = f"🔥{holiday} " if holiday else ""`，返回 `f"{mark}{prefix}{note.title}"`
- `build_notes_payload` 里三处 `_display_title(n)` 改为 `self._display_title(n)`

- [ ] **Step 4: 修改 cli.py**

构造 `WebhookNotifier` 时末尾传 `highlight_travel=settings.highlight_travel`。

- [ ] **Step 5: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS（现有四参数构造测试因默认值不受影响）

- [ ] **Step 6: 提交**

```bash
git add src/fare_radar/notifier.py src/fare_radar/cli.py tests/test_notifier_card.py
git commit -m "feat: mark highlighted holidays in push cards"
```

---

### Task 4: watcher 排序置顶

**Files:**
- Modify: `src/fare_radar/watcher.py`
- Test: `tests/test_watcher_highlight.py`

**Interfaces:**
- Consumes: `highlighted_label`（Task 2）、`Settings.highlight_travel`（Task 1）
- Produces: `run_once` 行为变化——配置非空时推送列表按命中置顶排序

- [ ] **Step 1: 写失败测试**

```python
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from fare_radar.config import Blogger, Settings
from fare_radar.models import Note
from fare_radar.watcher import run_once

UID = "4304988717" + "0" * 12


def settings(highlight=()):
    s = Settings(
        bloggers=[Blogger("h", UID, "博主A", "tok")],
        interval_seconds=3600, webhook_platform="wecom", webhook_url="https://h",
        webhook_secret=None, db_path=None,
    )
    return replace(s, highlight_travel=highlight)


def notes():
    # 时间顺序：五一最旧，普通居中，国庆最新
    return [
        Note("609a42f4" + "0" * 16, UID, "27年正五一上海往返美国4299", "t"),
        Note("60a00000" + "0" * 16, UID, "上海往返日本2600", "t"),
        Note("60b00000" + "0" * 16, UID, "27年国庆意大利4400", "t"),
    ]


class Source:
    def __init__(self, items):
        self.items = items
    def check_login(self): return True
    def list_notes(self, b): return list(self.items)
    def refresh_token(self, b): return None
    def get_note_detail(self, note): return "正文"


@pytest.fixture
def store(tmp_path):
    from fare_radar.store import Store
    s = Store(tmp_path / "s.db")
    s.initialize()
    s.mark_blogger_seen(UID, [])
    return s


def _pushed_titles(store, cfg):
    pushed = []
    class N:
        def send(self, t, lines): pass
        def send_notes(self, t, notes, names):
            pushed.extend(n.title for n in notes)
    run_once(cfg, Source(notes()), store, N(), sleep=lambda _: None)
    return pushed


def test_highlight_sorts_matching_notes_first(store):
    # 配置只突出五一：五一置顶，其余保持原相对顺序（普通→国庆）
    assert _pushed_titles(store, settings(("2027-五一",))) == [
        "27年正五一上海往返美国4299", "上海往返日本2600", "27年国庆意大利4400",
    ]


def test_multiple_highlights_keep_relative_order(store):
    # 配置五一+国庆：两者都置顶，按原相对顺序（五一→国庆），普通殿后
    assert _pushed_titles(store, settings(("2027-五一", "2027-国庆"))) == [
        "27年正五一上海往返美国4299", "27年国庆意大利4400", "上海往返日本2600",
    ]


def test_no_highlight_keeps_original_order(store):
    assert _pushed_titles(store, settings()) == [
        "27年正五一上海往返美国4299", "上海往返日本2600", "27年国庆意大利4400",
    ]
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_watcher_highlight.py -v`
Expected: FAIL（配置时顺序不符，或 llm 路径干扰）

- [ ] **Step 3: 实现排序**

在 `watcher.py` 的 `flight_notes` 确定后、广告过滤之前插入：

```python
if settings.highlight_travel:
    flight_notes.sort(
        key=lambda n: highlighted_label(
            n.title, published_at_from_note_id(n.note_id),
            settings.highlight_travel,
        ) is None
    )
```

新增 import：`from .travel_date import highlighted_label`。

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/watcher.py tests/test_watcher_highlight.py
git commit -m "feat: sort highlighted holidays first in push"
```

---

### Task 5: 端到端验证与文档

**Files:**
- Modify: `README.md`
- 提交设计文档与计划

- [ ] **Step 1: README 补充**

在「配置」一节的环境变量列表里加：

```bash
export FR_HIGHLIGHT_TRAVEL=2027-五一,2027-国庆   # 推送中突出指定出行时间，留空关闭
```

并加一句说明：多个用逗号分隔，命中的笔记在推送中置顶并加「🔥节日」标记，不影响看板和入库。

- [ ] **Step 2: 全量测试与提交**

```bash
.venv/bin/python -m pytest tests/ -q
git add README.md docs/superpowers/specs/2026-12-15-mayday-push-design.md docs/superpowers/plans/2026-12-15-highlight-travel-push.md
git commit -m "docs: highlight travel push design and plan"
```

Expected: 全部测试通过，工作区干净
