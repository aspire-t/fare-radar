# 看板展示 LLM 调用明细

日期：2026-12-14

## 目标

在数据看板上展示每次 LLM 广告判断的记录（时间、笔记标题、结果），可翻页，方便统计调用次数和频率。

## 现状

- `ad_filter.is_ad` 每次判断只打一条日志到容器 stdout，网页读不到
- web 容器只读挂载 `./docker-data/watch:/app/data:ro`，与 fare-radar 共享同一个 SQLite 文件
- 广告过滤已启用，每天预计 1-3 次调用

## 已确认的决定

- 数据源：SQLite 新增 `llm_calls` 表（用户选的）
- 展示：完整明细，每次一行，可翻页（用户选的）
- web 容器只读，不写入；写入只在 fare-radar 的 `ad_filter`

## 设计

### 1. 新表 `llm_calls`

在 `Store.initialize()` 里 `CREATE TABLE IF NOT EXISTS`：

```sql
CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  note_id TEXT NOT NULL,
  title TEXT NOT NULL,
  verdict TEXT NOT NULL,       -- YES / NO / ERROR
  created_at TEXT NOT NULL     -- UTC ISO 8601
)
```

索引：`CREATE INDEX IF NOT EXISTS idx_llm_calls_created ON llm_calls(created_at DESC)`。

### 2. 写入

`Store` 新增 `record_llm_call(note: Note, verdict: str) -> None`：插入一行，`verdict` 取 `YES`/`NO`/`ERROR`，`created_at` 用 `datetime.now(timezone.utc).isoformat()`。

`ad_filter.is_ad` 新增可选参数 `store: Store | None = None`：
- 判定完成（含异常分支）后调用 `store.record_llm_call(note, verdict)`（`ERROR` 对应异常）
- 写入失败不影响判断结果（包在 try 里，只打 warning）—— 看板统计缺失不能影响推送
- `store=None` 时不写，保持现有测试行为

`watcher.run_once` 把 `store` 传给 `is_ad`（在 `_filter_ads` 里透传）。

### 3. API

`web.py` 新增 `GET /api/llm-calls?limit=20&offset=0`（limit 上限 100）：

```json
{
  "total": 15,
  "calls": [
    {"note_id": "...", "title": "...", "verdict": "YES", "created_at": "2026-12-14T02:45:38.892000+00:00"}
  ]
}
```

按 `created_at DESC, id DESC` 排序。表不存在时返回 `{"total": 0, "calls": []}`（兼容旧库——web 容器不会建表）。

### 4. 前端

在笔记列表上方、筛选区下方新增一个折叠区块「LLM 判断记录」：

```
┌ LLM 判断记录（共 15 次）                    [展开 ▼] ┐
├─ 时间（北京）      │ 笔记标题          │ 结果 ──────┤
│ 12-14 10:45       │ 五一机票…          │ 广告        │
│ 12-14 10:30       │ 上海往返日本2600   │ 普通        │
│ 12-14 10:15       │ …                  │ 失败        │
└───────────────────────────────────────────────────┘
            [上一页]  第 1/1 页  [下一页]
```

- 默认折叠，点击展开；展开状态在自动刷新时保留
- 每页 20 条；翻页按钮保留页码
- 结果用中文：`YES`→广告，`NO`→普通，`ERROR`→失败，配色区分
- 时间用 Asia/Shanghai 显示（复用 `fmtDate`）
- 标题用 `esc()` 转义，防 XSS
- 空数据时显示「暂无记录」

### 5. 不做

- 不做图表（用户选的是明细）
- 不展示 API key 或任何凭证
- 不把记录写进 notes 表，不改现有笔记字段
- 不在 web 容器建表（只读）

## 验证

- 单测：`record_llm_call` 写入并读出；`is_ad` 三种结果都写库；写入失败不影响判断；`/api/llm-calls` 分页与旧库兼容
- 端到端：真实判断一次后，页面明细出现对应记录
