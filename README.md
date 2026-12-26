<div align="center">

# fare radar

**机票笔记雷达** · 定时监控小红书博主，发现低价机票新帖就推送到群机器人

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![SQLite](https://img.shields.io/badge/State-SQLite-003B57?logo=sqlite&logoColor=white)
![Webhook](https://img.shields.io/badge/Webhook-企业微信%20%7C%20钉钉%20%7C%20飞书-2EAD33)

<img src="docs/screenshots/dashboard.png" alt="fare radar 数据看板" width="880">

</div>

## 它能做什么

- **定时监控**：按间隔轮询指定小红书博主的公开笔记，只推送博主名、标题和链接，不复制正文、不做内容筛选。
- **智能推送**：标注笔记星级；命中指定出行假期时置顶并加「🔥节日」标记；可选 LLM 广告过滤，广告只入库不推送。
- **数据看板**：按博主、日期、出发地/目的地、出行假期、星级筛选，支持标题搜索与推荐排序，还能查看 LLM 判断记录。
- **省心运行**：SQLite 去重入库、重启不重复推送；低频博主自动降频、夜间静默、token 失效自动刷新并报警。

## 使用流程

```mermaid
flowchart LR
    A[配置博主列表] --> B[启动 MCP 并扫码登录]
    B --> C[fare-radar 定时轮询]
    C --> D{发现新笔记?}
    D -- 否 --> C
    D -- 是 --> E{广告过滤<br/>可选}
    E -- 广告 --> F[只入库]
    E -- 普通 --> G[写入 SQLite]
    G --> H[Webhook 推送]
    G --> I[Web 看板筛选查看]
```

1. **准备小红书登录态**：启动 [xiaohongshu-mcp](https://github.com/xpzouying/xiaohongshu-mcp)，用登录工具扫码登录一次。
2. **配置监控博主**：填写 `config/bloggers.yaml`（`handle`、`user_id`、`name`、`xsec_token`）。
3. **启动采集服务**：用 Docker Compose 或本地 Python 运行，首次启动只建立基线，不推送历史笔记。
4. **接收推送 / 查看看板**：新帖会推送到企业微信、钉钉或飞书；浏览器打开 `http://127.0.0.1:8090` 可筛选查看全部入库笔记。

> **注意**：跑 MCP 期间不要用网页端登录同一小红书账号，否则会把 MCP 的登录态挤下线。手机 App 不受影响。

## 快速开始

### 方式一：Docker Compose（推荐）

```bash
git clone git@github.com:aspire-t/fare-radar.git
cd fare-radar

# 1. 准备博主配置
cp config/bloggers.yaml.example config/bloggers.yaml
# 编辑 config/bloggers.yaml，填入要监控的博主

# 2. 配置 webhook（可写入项目根目录 .env）
cat > .env <<'EOF'
FR_WEBHOOK_PLATFORM=wecom
FR_WEBHOOK_URL=https://example.com/webhook
FR_WEBHOOK_SECRET=
EOF

# 3. 启动 MCP、采集服务和数据看板
docker compose up -d
docker compose logs -f fare-radar
```

首次使用需要完成 MCP 登录：登录态保存在 `./docker-data/mcp/cookies.json`。可以调用 MCP 工具 `get_login_qrcode` 扫码，或用 agent-browser 导出 cookie 写入该文件（格式 `{"version":2,"seed":...,"cookies":[...]}`）。

只启动采集服务（不含看板）：

```bash
docker compose up -d mcp fare-radar
```

### 方式二：本地运行

环境要求：Python 3.11+，本地运行的 [xiaohongshu-mcp](https://github.com/xpzouying/xiaohongshu-mcp) 监听 `http://localhost:18060/mcp`，以及一个 webhook 机器人地址。

```bash
python -m venv .venv
.venv/bin/python -m pip install -e .

cp config/bloggers.yaml.example config/bloggers.yaml
# 编辑 config/bloggers.yaml

# 只检查 MCP 登录状态
.venv/bin/python -m fare_radar --check

# 跑一轮，适合验证
.venv/bin/python -m fare_radar --once

# 常驻运行
.venv/bin/python -m fare_radar
```

常驻运行也可以用 nohup：

```bash
nohup .venv/bin/python -m fare_radar >> fare-radar.log 2>&1 &
```

`--config DIR` 可指定配置目录，默认 `config/`。CLI 会自动读取项目根目录 `.env` 中的 `FR_*` 变量（不覆盖已有环境变量）。

## 配置说明

### 博主列表：`config/bloggers.yaml`

```yaml
bloggers:
  - handle: XIAOYANYA115              # 小红书号，可含字母
    user_id: "6123689e000000000100930d"  # 主页 URL /user/profile/<id> 里的 24 位十六进制 ID
    name: 博主A                        # 推送时显示的名字
    xsec_token: ""                     # 从该博主笔记链接中取到的访问令牌
    enabled: true                      # 设为 false 可临时停用该博主
```

`user_id` 不是小红书号、也不是纯数字，可用 `scripts/resolve_handles.py` 从浏览器解析；`xsec_token` 从该博主笔记链接中获取。

### 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `FR_WEBHOOK_PLATFORM` | `wecom` | 机器人平台：`wecom` / `dingtalk` / `feishu` |
| `FR_WEBHOOK_URL` | 空 | 机器人 webhook 地址；留空时只打日志不发送 |
| `FR_WEBHOOK_SECRET` | 空 | 钉钉加签密钥（仅钉钉加签需要） |
| `FR_MCP_ENDPOINT` | `http://localhost:18060/mcp` | xiaohongshu-mcp 地址；Docker Compose 内为 `http://mcp:18060/mcp` |
| `FR_INTERVAL_SECONDS` | `1800` | 轮询间隔（秒） |
| `FR_QUIET_START` / `FR_QUIET_END` | `1` / `8` | 夜间静默起止小时，期间暂停轮询 |
| `FR_TIMEZONE` | `Asia/Shanghai` | 静默时段使用的时区 |
| `FR_LOW_TIER_EVERY` | `3` | 低频博主每 N 轮扫描一次 |
| `FR_JITTER_RATIO` | `0.2` | 轮询间隔随机抖动比例 ±20% |
| `FR_DB_PATH` | `data/state.sqlite3` | 状态库路径 |
| `FR_HIGHLIGHT_TRAVEL` | 空 | 推送中突出指定出行时间，逗号分隔，如 `2027-五一,2027-国庆` |
| `FR_LLM_ENDPOINT` | 空 | OpenAI 兼容接口地址；留空关闭广告过滤 |
| `FR_LLM_API_KEY` | 空 | LLM API Key，只写本地 `.env`，不要提交 |
| `FR_LLM_MODEL` | `cn:glm-5.3-flash` | 广告判断与帖子质量评分使用的模型 |
| `FR_QUALITY_ENABLED` | `1` | 是否对新帖做质量评分（需要配置 `FR_LLM_ENDPOINT`） |

webhook 地址获取方式：在企业微信 / 钉钉 / 飞书的群设置里添加「自定义机器人」，复制它给的 webhook URL。钉钉若选择加签，把密钥填到 `FR_WEBHOOK_SECRET`。

`FR_HIGHLIGHT_TRAVEL` 格式为 `YYYY-节日`，命中的笔记在推送中排到最前，标题前加「🔥节日」标记；留空即关闭，不影响看板和入库。

首次纳入监控的博主只建立基线，不推送历史笔记。状态存在 SQLite，重启后不会重复推送。webhook 发送失败时本轮不写库，下一轮重试。

## 博主质量画像

配置 `FR_LLM_ENDPOINT` 后，新帖入库时会按 4 个维度（信息完整、具体可信、实用价值、表达清晰）各打 1–5 分并缓存，用于生成「博主质量画像」：按近 90 天机票相关帖子做时间衰减加权，并向全局均值收缩；同时展示高分帖占比、广告率、非机票内容占比、发帖频率和建议标签（值得关注 / 观察 / 可以考虑取关）。质量分与现有星级（是否适合节假日从上海/江浙沪出发）分开计算。

给历史帖子补评分（默认近 90 天，`--days 0` 表示全部）：

```bash
docker compose run --rm fare-radar python -m fare_radar --score-backfill --days 90
```

## 数据看板

浏览器打开 `http://127.0.0.1:8090` 查看入库笔记。服务只监听本机，不对外暴露。

```bash
docker compose up -d web    # 单独启动看板（独立于采集服务）
```

<img src="docs/screenshots/dashboard-filter.png" alt="按出发地、目的地、出行时间和推荐排序筛选" width="880">

**筛选与搜索**

- **博主 / 时间**：博主下拉、自定义日期区间，以及「近 7 天 / 近 30 天 / 今年 / 全部」快捷按钮。时间按笔记**发布时刻**计算（从 note_id 提取），不是入库时间。
- **路线**：出发地和目的地下拉（选项带命中条数），从标题里的地名用词表解析，包含城市和区域（江浙沪、大湾区、东南亚等）。标题是自由文本，约 31% 的笔记能同时识别出出发地和目的地，找不到时可用文本搜索兜底。文本搜索只搜标题，不搜正文。
- **出行时间**：解析标题中的「27年五一」「国庆」「正春节」等假期，按 `年份 + 节日` 筛选。写了年份直接用，没写年份的根据发布时间推断（11 月发的「五一」算次年五一）。覆盖元旦、春节、清明、五一、端午、中秋、国庆 7 个节日，卡片上会显示「出行 2027 五一」。出行时间实时从标题解析，不入库。
- **星级**：按标题（及可用正文）中的出发地、节假日等信息计算。标题里没有出发地词但有节假日时，会抓一次正文补出发地词参与判定，正文一并入库供看板使用；仅对文字正文有效，图片里的出发地读不到，历史笔记不回填正文。
- **排序**：默认按发布时间（最新在前）；「推荐排序」按时间与星级加权：`score = 星级 × 2 + max(0, 12 - 距今天数 × 0.8)`（今天 +12 分，每天减 0.8，15 天后归零）。近期高星优先，老帖之间按星级排。

所有筛选条件可叠加，列表按发布时间倒序，每 30 秒自动刷新，筛选条件不会被刷新打断。

**其他**

- 看板上的「LLM 判断记录」折叠区展示每次广告判断的时间（北京）、笔记标题和结果（广告/普通/失败），每页 20 条可翻页；只记录启用广告过滤之后发生的调用。
- 看板只读数据库，不展示 `xsec_token`；笔记链接经后端重定向跳转，令牌不出现在页面源码里。

## 广告过滤（可选）

推送前用 LLM 判断笔记是否在推广某个 App，是广告则跳过推送，但仍照常入库、照常在看板显示。**默认关闭**，行为与以前完全一致。

启用需要在 `.env`（已被 gitignore）里配置：

```bash
FR_LLM_ENDPOINT=http://workbuddy2api:7863/v1   # WorkBuddy2API（OpenAI 兼容）
FR_LLM_API_KEY=<你的 API key>                   # 只写本地 .env，不进仓库
FR_LLM_MODEL=cn:glm-5.3-flash                   # 可省略，这是默认值
```

`FR_LLM_ENDPOINT` 为空即关闭。改完需重建容器：`docker compose up -d --force-recreate fare-radar`。

**网络前提**：WorkBuddy2API 容器只把端口映射到宿主机的 `127.0.0.1`，从 fare-radar 容器用 `host.docker.internal` 访问会被重置。必须先把它接入 compose 网络，才能用容器名访问：

```bash
docker network connect fare-radar_default workbuddy2api
```

该连接对运行中的容器持久有效；如果 workbuddy2api 被重建，需重新执行。

只对即将推送的笔记判断；正文缺失时会补抓一次。API 失败、超时或拿不准时一律推送（不误杀）。判断逻辑只有一次轻量请求，超时 5 秒。

## 运维与排障

### token / 登录态失效

`xsec_token` 可能过期。服务会尝试用 `handle` 搜索并自动刷新；失败时通过 webhook 报警，需按博主笔记链接重新取 token 写入配置。登录态失效时同样会报警，需重新扫码。

### 常用命令

```bash
docker compose up -d          # 启动 MCP、fare-radar 和看板
docker compose logs -f fare-radar
docker compose down           # 停止
```

```bash
.venv/bin/python -m fare_radar --check   # 检查 MCP 登录状态
.venv/bin/python -m fare_radar --once    # 只跑一轮
.venv/bin/python -m fare_radar           # 常驻轮询
```

### 未解析的博主

以下 2 个小红书号在浏览器搜索时没有精确匹配到用户主页，暂未纳入监控：

- `flightsfinder`
- `A131458888`

如需监控，请手动确认其主页 URL 中的 24 位十六进制 `user_id` 和 `xsec_token`，填入 `config/bloggers.yaml` 对应条目。
