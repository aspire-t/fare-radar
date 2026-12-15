# 星级判定修正 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复「不请假」在正文里误加分、以及正文明确请假却不降级的问题。

**Architecture:** `star_level` 改为分开接收 title 和 context；「不请假」卖点只看标题；正文的请假信号用正则识别，命中则取消 5★/4★ 资格但保底 3★。调用点改为分参传入，现有单参调用保持兼容。

**Tech Stack:** Python 3.12、pytest

**Spec:** `docs/superpowers/specs/2026-12-15-star-leave-design.md`

## Global Constraints

- `star_level(title: str, context: str = "") -> int`，默认空 context 保证所有现有 `star_level("...")` 调用和测试结果不变
- 「不请假」加分只看 title，不看 context
- 正文请假信号命中时：5★→3★、4★→3★；3★ 保底不受影响；2★/1★ 不变
- 请假正则不追求穷尽；拿不准按「无信号」处理，不擅自降级
- 「不请假」「不用请假」「无需请假」「少请假」不能被判为请假信号
- 不改词表、不改推送数量/排序、不改看板筛选、不改入库

## Review Focus

- 博主签名「专心于分享少请假、不请假的旅行思路」在正文 → 不加分（Task 1 测试覆盖）
- 标题「国庆不请假 上海往返巴黎」→ 仍 4 星（Task 1 测试覆盖）
- 正文「正春节不请假往返只要1k1」→ 不加分（不是标题），但也不算请假信号（Task 1 测试覆盖）
- 「正五一 + 上海 + 正文请3玩7天」→ 3 星（Task 2 测试覆盖）
- 「请1.5玩6」「请4休9」「请2天假」「需要请假」四种写法都能识别（Task 1 测试覆盖）

---

### Task 1: 请假信号识别与星级接口

**Files:**
- Modify: `src/fare_radar/filter.py`
- Test: `tests/test_star_level.py`

**Interfaces:**
- Consumes: 现有 `star_level`
- Produces: `star_level(title: str, context: str = "") -> int`；`_needs_leave(context: str) -> bool`（模块私有）

- [ ] **Step 1: 写失败测试**

```python
from fare_radar.filter import star_level

# 接口改为分参，现有单参行为不变
def test_backward_compatible_single_arg():
    assert star_level("正五一上海往返美国4299") == 5
    assert star_level("27年五一 上海往返巴厘岛 2600") == 2


def test_no_leave_only_in_title():
    # 标题有不请假 → 4 星
    assert star_level("国庆不请假 上海往返巴黎") == 4
    # 正文有不请假（博主签名）→ 不加分
    assert star_level("27年五一 上海往返巴厘岛", "专心于分享少请假、不请假的旅行思路！") == 2
    # 正文真实不请假卖点也不加分
    assert star_level("27年五一 上海往返巴厘岛", "正春节不请假往返只要1k1") == 2


def test_leave_patterns_detected():
    ctx_variants = [
        "请3玩7天，3.1k",
        "请1.5玩6，广州-东京 2k3",
        "请4休9方案",
        "10.3-10.9 请2天假，含税往返2.5k",
        "这个也需要请假，都是全日空直飞",
        "请假时间也不算少，适合年假多的朋友",
    ]
    for ctx in ctx_variants:
        assert star_level("正五一上海往返美国4299", ctx) == 3, ctx


def test_negative_leave_phrases_not_matched():
    for ctx in ("完全不请假", "不用请假", "无需请假", "少请假"):
        assert star_level("正五一上海往返美国4299", ctx) == 5, ctx


def test_screenshot_case():
    title = "27年五一，上海3.1k巴厘岛直飞！ 2.6k中转"
    ctx = "1️⃣上海巴厘岛，5.3去5.10回，请3玩7天，3.1k"
    assert star_level(title, ctx) == 2
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_star_level.py -k "leave or screenshot or backward" -v`
Expected: FAIL（新签名不接受第二参数，或结果不符）

- [ ] **Step 3: 实现**

在 `filter.py` 新增：

```python
_LEAVE_PATTERNS = (
    re.compile(r"请\s*\d+(?:\.\d+)?\s*天?\s*(?:假|玩|休)"),
    re.compile(r"请假\s*(?:时间|天|话)"),
    re.compile(r"需要请假"),
    re.compile(r"请\s*\d+\s*玩\s*\d+"),
)

def _needs_leave(context: str) -> bool:
    return any(p.search(context) for p in _LEAVE_PATTERNS)
```

改 `star_level(title: str, context: str = "") -> int`：
- `has_no_leave = "不请假" in title`（**只看 title**）
- `needs_leave = _needs_leave(context)`
- 5★ 条件：`has_zheng and has_shanghai and not needs_leave`
- 4★ 条件：`(has_zheng and has_jzh and not needs_leave) or (has_no_leave and has_shanghai and not needs_leave)`
- 3★ 条件：`has_zheng`（保底，不受 needs_leave 影响）
- 2★/1★ 不变

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS（现有单参测试全过，因为 context 默认 ""）

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/filter.py tests/test_star_level.py
git commit -m "fix: distinguish title/context in star rating and handle leave signals"
```

---

### Task 2: 调用点改用分参

**Files:**
- Modify: `src/fare_radar/notifier.py`、`src/fare_radar/web.py`
- Test: `tests/test_star_level.py`、`tests/test_web_api.py`

**Interfaces:**
- Consumes: Task 1 的 `star_level(title, context)`

- [ ] **Step 1: 写失败测试**

```python
def test_card_uses_context_as_context_not_title():
    # 标题无"不请假"，正文有 → 不应升到 4 星
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    note = Note("n1", "uid", "27年五一 上海往返巴厘岛", "t",
                "专心于分享少请假、不请假的旅行思路！")
    n.send_notes("t", [note], {"uid": "A"})
    text = posted[0]["card"]["elements"][0]["text"]["content"]
    assert text.startswith("**⭐⭐ ")  # 2 星，不是 4 星
```

- [ ] **Step 2: 运行测试确认 RED**

Run: `.venv/bin/python -m pytest tests/test_star_level.py::test_card_uses_context_as_context_not_title -v`
Expected: FAIL（当前拼接传参仍是 4 星）

- [ ] **Step 3: 改调用点**

- `notifier.py:46`：`star_level(f"{note.title} {note.context}")` → `star_level(note.title, note.context)`
- `web.py:192`：`star_level(f"{row['title']} {row['context']}")` → `star_level(row["title"], row["context"])`

- [ ] **Step 4: 运行测试确认 GREEN**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/notifier.py src/fare_radar/web.py tests/test_star_level.py
git commit -m "fix: pass title and context separately to star_level"
```

---

### Task 3: 端到端与文档

**Files:**
- 提交设计文档与计划

- [ ] **Step 1: 全量测试与提交**

```bash
.venv/bin/python -m pytest tests/ -q
git add docs/superpowers/specs/2026-12-15-star-leave-design.md docs/superpowers/plans/2026-12-15-star-leave.md
git commit -m "docs: star rating leave handling design and plan"
```

Expected: 全部测试通过，工作区干净
