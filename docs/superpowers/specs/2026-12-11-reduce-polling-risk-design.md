# 降低风控风险：分层轮询 + 失败退避

日期：2026-12-11

## 目标

在不明显增加新帖发现延迟的前提下，减少 MCP 请求总量、打破固定节奏，降低账号被风控的概率。

## 现状与问题

- 21 个博主，`FR_INTERVAL_SECONDS=1800`（30 分钟）一轮，静默 1:00–8:00
- 每轮：1 次 `check_login` + 21 次 `user_profile` ≈ 22 次请求；每天约 34 轮 ≈ 750 次请求
- 轮次间隔固定 1800 秒、博主间隔固定 3–6 秒、博主顺序固定 — 高度规律，本身就是风控特征
- 失败时 `fetch_with_retry` 重试 3 次（间隔 3 秒），`TokenExpiredError` 还会补一次 `search_feeds` — 风控触发时反而加剧
- 近 30 天发帖分布：97/85/62/60/53/52/51/43/41/38/38/37/37/31/29/26/24/15/14/8/4 — 差 24 倍，分层有实际意义

## 已确认的决定

- 方案 C：按博主发帖密度分层 + 失败退避。
- 不改表结构，用现有 `notes.note_id` 里的时间戳算发帖密度。
- 分层是**相对的**：按近 30 天发帖数排序，前 60% 为高频、后 40% 为低频，不写死阈值 — 博主活跃度会变，固定阈值会过期。
- 失败退避分两级：单博主连续失败 → 该博主临时跳过；全局连续失败 → 整轮退避。

## 设计

### 1. 新增 `src/fare_radar/pacing.py`

```python
def assign_tiers(store: Store, blogger_ids: list[str], now: datetime) -> dict[str, str]
```
- 从 store 取每个博主的 note_id，用 `published_at_from_note_id` 算时间
- 统计近 30 天发帖数，排序后前 60% 标 `high`，其余 `low`
- 无历史数据的博主（新加的）默认 `high`，避免漏新博主
- 每次 `run_once` 开头算一次，成本仅为本地 SQLite 查询

```python
def should_skip(blogger_id: str, tier: str, round_index: int, high_every: int, low_every: int) -> bool
```
- 高频每轮扫；低频每 `low_every` 轮扫一次（默认 3，即 90 分钟）
- 用 `round_index % low_every == tier_offset` 决定，让低频博主分散到不同轮次，不集中在一轮
- `high_every` 保留参数但最终设为 1（高频不跳）

```python
class Backoff:
    failures: dict[str, int]      # blogger_id -> 连续失败次数
    global_failures: int
    def record_success(self, blogger_id): ...
    def record_failure(self, blogger_id): ...
    def skip_until(self, blogger_id) -> datetime | None
    def global_pause(self) -> float
```
- 单个博主连续失败 1 次不跳过（容忍偶发），2 次起跳过，跳过时长 `min(2^failures * 30秒, 30分钟)`
- 整轮全部扫描的博主失败 → 全局连续失败 +1，有任一成功则清零
- `global_pause() -> float` 返回**额外增量**（不是总间隔）：`min(base * (2^global_failures - 1), 4小时)`，其中 base = `settings.interval_seconds`。这样 CLI 的 `base + jitter + pause` 不会重复计入基础间隔。裁定：审阅者指出原草图的公式会重复计入，明确为增量。
- Backoff 状态只在进程内存中，重启清零 — 不入库，避免表结构变更

### 2. 修改 `watcher.py`

- 新增 `@dataclass class Pacing`：`tiers: dict[str, str]`（`assign_tiers` 产出）、`round_index: int`、`backoff: Backoff`、`skipped: set[str]`（本轮跳过的博主）
- `run_once` 新增可选参数 `pacing: Pacing | None = None`；`None` 时保持现有行为（全部博主、重试 3 次、token 刷新补拉）
- 传入 pacing 时：
  - 用 `assign_tiers` 分层，按 `should_skip` 过滤本轮要扫的博主，跳过的记入 `pacing.skipped`
  - 拉取走 `fetch_with_retry(..., attempts=1)` 且**禁用 token 刷新补拉**（裁定：设计已把 `search_feeds` 列为风险放大器，pacing 模式下不能保留；代价是 token 失效当轮漏采该博主，等自然恢复）
  - 每个博主结束后 `backoff.record_success` / `backoff.record_failure`
  - 本轮实际扫描的博主**全部失败**时 `backoff.record_global_failure()`；有任一成功则 `backoff.record_global_success()`；本轮扫描数为 0 不算全局失败
  - 跳过博主不算 failed，不触发全局退避
  - 现有的「采集失败」通知在 pacing 模式下仍发送（让用户知道出问题），但不会每轮重复——全局退避会拉长间隔


### 3. 修改 `cli.py`

- 主循环维护 `round_index` 和 `Backoff` 实例
- 每轮间隔 = `settings.interval_seconds` + 随机抖动 ±20% + `backoff.global_pause()`
- 随机抖动用 `random.uniform(-0.2, 0.2)`；下限保护不小于 60 秒
- 静默逻辑不变
- `--once` 模式不启用 pacing（手动跑一轮应覆盖全部博主）

### 4. 配置项

`Settings` 新增两个带默认值的字段：
- `low_tier_every: int = 3`（低频博主每 3 轮扫一次）
- `jitter_ratio: float = 0.2`（轮间隔随机抖动比例）

`docker-compose.yml` 加对应环境变量 `FR_LOW_TIER_EVERY`、`FR_JITTER_RATIO`，并把 `FR_INTERVAL_SECONDS` 默认值同步从 1800 改为 3600（裁定：审阅者指出 compose 会覆盖代码默认值，不同步则效果预估不成立）。README 里的默认值一并更新。

`Settings.interval_seconds` 默认值从 1800 改为 3600（60 分钟）— 配合分层后，高频博主 60 分钟一轮、低频 180 分钟一轮，总请求量约为现在的 40%。

### 5. 效果预估

| 项目 | 现在 | 改后 |
|---|---|---|
| 高频博主 | 21 人 / 30 分钟 | 13 人 / 60 分钟 |
| 低频博主 | — | 8 人 / 180 分钟 |
| 每天 user_profile 请求 | ~714 | ~230 |
| 节奏 | 固定 30 分钟 | 60 分钟 ±20% 抖动 |
| 失败处理 | 重试 3 次 | 跳过 + 指数退避 |
| 最坏发现延迟 | 30 分钟 | 高频 72 分钟 / 低频 216 分钟 |

## 不做什么

- 不改 `check_login` 频率（每轮一次，成本低）
- 不改 MCP 调用方式或抓取逻辑
- 不改广告过滤（LLM 请求不走 MCP，不算风控额度）
- 不把退避状态入库
- 不改静默时段

## 验证

- 单测：`assign_tiers` 按 60/40 分层、新博主默认高频；`should_skip` 低频博主分散到不同轮次；`Backoff` 单次失败不跳过、两次起跳过、成功后重置、全局失败加倍；`cli` 抖动在 ±20% 内且不小于 60 秒
- 集成：`run_once` 带 pacing 时跳过低频博主、失败不重试、全失败触发全局 pause
- 手工：跑一轮 `--once` 确认覆盖全部博主（pacing 不生效）
