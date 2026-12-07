# 正文参与星级判定：设计

日期：2026-12-07

## 目标

让看板上的星级和推送一致：标题有节假日但缺出发地时，读正文补出发地词参与星级判定，并把正文存库供看板使用。

## 已确认的决定

- 方案 C：修看板的不一致，条件读取正文。
- 抓取条件收紧为「标题有节假日 且 标题没有地区词」。我按你在 C 里的选择定：标题既无节假日又无地区词的帖子不再抓正文（如「2.3K直飞往返悉尼」，反正星级只会是 1★）。

## 现状与问题

- `Note` 已有 `context` 字段；`watcher._enrich_missing_region` 会抓正文，条件是「标题没有地区词」。
- `notifier._display_title` 用 `star_level(title + " " + context)`，所以**推送**时正文已经参与星级。
- 但 `store.commit_notes` 存的是未 enrich 的 `new_notes`，**正文没入库**。
- 看板 `web.api_notes` 用 `star_level(row["title"])`，看不到正文，所以看板星级和推送不一致。
- 实测「国庆澳洲悉尼」的正文只有话题标签，没有出发地词——这条帖子读正文也是 1★，属于已知 limitation，不解决。

## 改动

1. **Store**：`initialize()` 对已有库执行 `ALTER TABLE notes ADD COLUMN context TEXT NOT NULL DEFAULT ''`（用 `PRAGMA table_info` 判断列是否存在，幂等）。`commit_notes` 写入 `context`。
2. **Watcher**：
   - `_enrich_missing_region` 的抓取条件从「标题没地区词」改为「标题有节假日 且 标题没地区词」。
   - 对 `new_notes`（全部新入库笔记）做 enrich，而不是只对 `flight_notes`（推送子集），这样入库的都带 context。
   - 推送的 `flight_notes` 从 enrich 后的 notes 里筛。
3. **Web API**：`api_notes` SELECT 加 `context` 列，星级用 `star_level(f"{title} {context}")`。响应 JSON 不暴露 context（只用于算星级）。

## 明确不做

- 不做图片 OCR（「上海⇄悉尼」在图片里，正文读不到）。
- 不改星级规则本身。
- 不回填历史数据的 context：旧帖 context 为空，看板星级维持按标题算；只有改动后新入库的笔记才有 context。若以后要回填，是另一个任务。

## 验证

- 单测：migration 幂等（新库/旧库）；`_enrich_missing_region` 条件（有节假日无地区词→抓；无节假日无地区词→不抓；有地区词→不抓）；context 入库；看板 API 星级用正文。
- 集成：跑一轮 `--once`，确认新帖子 context 入库；看板 API 返回的 star_level 与推送一致。
