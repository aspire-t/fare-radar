# 推送中可配置地突出指定出行时间

日期：2026-12-15

## 目标

通过环境变量配置一个或多个出行时间（如 2027 五一 + 2027 国庆），推送时把这些笔记排在最前，并在标题前加对应节日标记。可随时开关、随时改选，不改代码。

## 已确认的决定

- 作用范围：**推送内容**（飞书/企业微信/钉钉卡片），不是看板
- 配置开关：`FR_HIGHLIGHT_TRAVEL`，逗号分隔的出行时间值，留空即关闭
- 格式用看板已有的 `travel_label.value`，即 `YYYY-节日`，如 `2027-五一,2027-国庆`
- 多选时所有匹配的笔记都置顶，标记显示对应节日（如 `🔥五一`、`🔥国庆`）
- 组内保持原有顺序；不匹配的笔记跟在后面，顺序不变
- 不误伤：判断出错、时间未知、配置为空时不加标记、不置顶，按原样推送

## 现状

- `watcher.run_once` 确定 `flight_notes` 后调 `build_cards(flight_notes)` 分批推送
- `notifier._display_title(note)` 用 `star_level(title + context)` 加星级前缀，三种平台共用
- `parse_travel_date(title, published_at)` 产出 `TravelDate`，其 `.value` 形如 `2027-五一`
- `published_at_from_note_id(note_id)` 可算发布时间
- `Settings` 是 frozen dataclass，新增字段必须带默认值并追加在末尾

## 设计

### 1. `config.py`

`Settings` 追加字段：

```python
highlight_travel: tuple[str, ...] = ()
```

`load_settings` 解析：

```python
raw = env.get("FR_HIGHLIGHT_TRAVEL", "")
highlight = tuple(
    item.strip()
    for item in raw.split(",")
    if item.strip()
)
```

不校验格式——写错的值匹配不到任何笔记，等于没配置，不报错（避免配置笔误导致推送失败）。

`docker-compose.yml` 的 fare-radar environment 加：

```yaml
FR_HIGHLIGHT_TRAVEL: ${FR_HIGHLIGHT_TRAVEL:-}
```

### 2. `travel_date.py` 新增判断函数

```python
def highlighted_label(
    title: str, published_at: datetime | None, targets: tuple[str, ...]
) -> str | None:
```

- `targets` 为空返回 None
- 调 `parse_travel_date(title, published_at)`，无结果返回 None
- `td.value in targets` 返回 `td.holiday`，否则 None

返回节日名（如「五一」）供标记使用；同时承担"是否匹配"的判断（非 None 即匹配）。

### 3. `watcher.py` 排序置顶

`_display_title` 和排序都需要 targets，从 `settings.highlight_travel` 取。

在 `flight_notes` 确定后、分批推送前插入：

```python
if settings.highlight_travel:
    flight_notes.sort(
        key=lambda n: highlighted_label(
            n.title, published_at_from_note_id(n.note_id),
            settings.highlight_travel,
        ) is None
    )
```

稳定排序：匹配者（`False`）排前，组内保持原顺序。

### 4. `notifier.py` 标题标记

`WebhookNotifier` 构造函数新增可选参数 `highlight_travel: tuple[str, ...] = ()`，存为实例字段。

`_display_title` 改为方法（或保留函数但接收 targets 参数）：

```python
def _display_title(self, note: Note) -> str:
    level = star_level(f"{note.title} {note.context}")
    prefix = "⭐" * level if level > 1 else ""
    holiday = highlighted_label(
        note.title, published_at_from_note_id(note.note_id), self.highlight_travel
    )
    mark = f"🔥{holiday} " if holiday else ""
    return f"{mark}{prefix}{note.title}"
```

三种平台共用此方法，一处改动全覆盖。

`cli.py` 构造 `WebhookNotifier` 时传入 `settings.highlight_travel`。

### 5. 不改

- 不改 `star_level`、推送数量、分批大小、静默时段
- 不改看板任何代码
- 不改入库内容和 filter 逻辑

## 示例配置

```bash
# 只突出 2027 五一
FR_HIGHLIGHT_TRAVEL=2027-五一

# 同时突出 2027 五一和国庆
FR_HIGHLIGHT_TRAVEL=2027-五一,2027-国庆

# 关闭
FR_HIGHLIGHT_TRAVEL=
```

推送效果：

```
🔥五一 ⭐⭐⭐⭐⭐ 正五一上海往返美国4299
🔥国庆 ⭐⭐⭐ 正国庆往返意大利4400
普通标题...
```

## 验证

- 单测：配置解析（单值/多值/空白/留空）；`highlighted_label` 对匹配返回节日名、不匹配返回 None；排序置顶且组内顺序不变；标记只加在匹配笔记上；三种平台 payload 都能看到标记；配置为空时行为与现在完全一致
- 集成：用真实 `Settings` + `Notifier` 构造 payload 验证输出
