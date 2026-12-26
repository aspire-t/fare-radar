# 博主质量评分实施计划

日期：2026-12-26

1. store：新增 `post_quality` 表与 `save_quality` / `cached_quality` / `update_note_context` 方法，迁移幂等。
2. quality 模块：
   - 评分提示词、响应解析校验、`score_note`（缓存 + LLM 调用 + 落库 + 失败日志）。
   - `aggregate_profiles` 纯函数：90 天窗口、45 天半衰期、m=5 收缩、背景指标与建议标签。
   - `backfill_quality`：按天数窗口枚举未评分笔记，补正文并评分。
3. config：`FR_QUALITY_ENABLED`（load_settings 默认开启，Settings 字段默认 False）。
4. watcher：新帖提交后，在开启且有 LLM 时补正文并评分；失败不影响推送。
5. web：`/api/blogger-profiles`、笔记质量字段、详情质量对象；兼容无 `post_quality` 表。
6. 前端：博主画像卡片区、笔记详情质量块、列表质量小标。
7. cli：`--score-backfill [--days N]`。
8. 文档与部署：README、docker-compose 环境变量。
9. 测试：新增 `tests/test_quality.py`、补充 store/web/watcher/cli 测试；跑全量 pytest。
