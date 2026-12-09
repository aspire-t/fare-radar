# LLM 广告过滤设计

日期：2026-12-09

## 目标

推送前用 LLM 判断笔记是否为广告（正文推广某 App），是广告则跳过推送但仍入库。不误杀——只有明确判定为广告才过滤。

## 已确认的决定

- 用 LLM（用户选的），不维护词表。
- 用 **WorkBuddy2API**（`http://127.0.0.1:7863/v1`，OpenAI 兼容），不用 qoder2api（用户说不能提供 API）。
- 模型定为 **`cn:glm-5.3-flash`**：实测两个广告判断样例输出严格的 `YES`/`NO`，credit=0，响应快。
  - 备选 `cn:hy4flash` 判断也正确，但输出带 reasoning 且每次 0.01–0.02 credit。
  - `cn:quick-answer` 不遵守 system prompt（输出长篇分析），**不可用**。
- 不误杀优先：只有明确是广告才过滤，拿不准的一律推送。
- 只对即将推送的笔记抓正文并判断（方案 B），不推送的笔记不额外请求。
- API key 从环境变量 `FR_LLM_API_KEY` 传入，不写进代码或仓库文件。
- 默认关闭：`FR_LLM_ENDPOINT` 为空时完全跳过 LLM 判断，保持现有行为。

## 现状

- `watcher.run_once` 当前：对 `new_notes` 整体抓正文（条件：标题有节假日且无地区词），从 enrich 结果里取 `flight_notes` 推送。
- 广告帖的正文里含应用名（如「携程」「去哪儿」等），词表列不全，改用 LLM 语义判断。
- `get_feed_detail` 返回 `data.note.desc` 作为正文。
- `Settings` 是 frozen dataclass，测试里多处直接构造，新增字段**必须带默认值**。

## 改动

### 1. 新增 `src/fare_radar/ad_filter.py`

```python
is_ad(note: Note, settings: Settings, client=None) -> bool
```

- `client` 是 httpx 兼容客户端（有 `.post()`）；默认新建 `httpx.Client()`，测试注入假客户端。
- 请求 `POST {settings.llm_endpoint}/chat/completions`：
  - headers 带 `Authorization: Bearer {settings.llm_api_key}`（key 为空时不带）
  - body：`{"model": settings.llm_model, "messages": [...], "max_tokens": 20}`
- System prompt：
  ```
  你是小红书机票笔记审核员。判断笔记是否在推广某个 App/应用/平台。
  广告的定义：明确推荐用户下载、注册、使用某个 App 或网站来订票，或提到某平台名称并引导使用。
  以下不算广告：
  - 只是提到自己在某平台看到价格（「某程上看到的」）
  - 航司官方促销、信用卡活动
  - 纯票价分享，没有引导使用某应用
  只回答 YES 或 NO。拿不准时回答 NO。
  ```
- User content：`标题：{title}\n正文：{context}`
- 返回 `YES` → True，其他（含 API 失败、超时、解析失败、NO）→ False（不误杀）
- 超时 5 秒，失败打 warning 日志，不抛异常

### 2. 配置

`config.py` 的 `Settings` 增加三个带默认值的字段：

- `llm_endpoint: str = ""`（`FR_LLM_ENDPOINT`，默认空=禁用）
- `llm_model: str = "cn:glm-5.3-flash"`（`FR_LLM_MODEL`）
- `llm_api_key: str | None = None`（`FR_LLM_API_KEY`）

`docker-compose.yml` 的 `fare-radar` 服务：

- `FR_LLM_ENDPOINT: ${FR_LLM_ENDPOINT:-}`
- `FR_LLM_MODEL: ${FR_LLM_MODEL:-cn:glm-5.3-flash}`
- `FR_LLM_API_KEY: ${FR_LLM_API_KEY:-}`
- `extra_hosts: ["host.docker.internal:host-gateway"]`（容器访问宿主机 7863）

### 3. watcher 集成

在 `flight_notes` 确定后、推送前：

```python
if settings.llm_endpoint and flight_notes:
    flight_notes = _filter_ads(flight_notes, source, settings, enriched)
```

`_filter_ads` 对 context 为空的推送笔记补抓一次正文（调 `source.get_note_detail`，去掉话题标签），把补抓结果同步回 `enriched` 以便入库，再逐条调 `is_ad`。抓正文失败的笔记不判断、直接推送（不误杀）。

已知限制：只对推送子集判断；非推送笔记即使有广告也不过滤。

### 4. 看板

被过滤的广告笔记照常入库，看板上仍可见（只是不推送）。暂不在卡片上标记 `[广告]`。

## 明确不做

- 不把整个系统改成 LLM agent。
- 不维护应用名词表。
- 不改变库结构（用现有 context 字段）。
- 不删除已入库的广告笔记。
- 不把 API key 写进仓库文件。

## 验证

- 单测：LLM 返回 YES → 过滤；返回 NO → 推送；API 失败/超时 → 推送（不误杀）；含「某程上看到的」→ NO；明确「下载XX App」→ YES；`llm_endpoint` 为空 → 不调用 LLM。
- 集成：用真实 WorkBuddy2API + `cn:glm-5.3-flash` 验证两个样例（已实测 YES/NO 正确）。

## 前置条件

WorkBuddy2API 已运行在宿主机 7863，API key 由用户通过环境变量 `FR_LLM_API_KEY` 提供（已实测 key 有效、55 个模型可用）。
