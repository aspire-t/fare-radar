# fare-radar

定时监控指定小红书博主的公开笔记，发现新帖就通过 webhook 机器人推送。只推送博主名、标题、链接，不抓正文、不做内容筛选。

## 前置条件

1. Python 3.11+。
2. 本地运行 [xpzouying/xiaohongshu-mcp](https://github.com/xpzouying/xiaohongshu-mcp)，监听 `http://localhost:18060/mcp`。用其登录工具扫码登录一次，保存登录态。
3. 一个 webhook 机器人地址（企业微信 / 钉钉 / 飞书）。

注意：跑 MCP 期间不要用网页端登录同一小红书账号，否则会把 MCP 的登录态挤下线。手机 App 不受影响。

## 安装

```bash
python -m venv .venv
.venv/bin/python -m pip install -e .
```

## 配置

1. 复制 `config/bloggers.yaml.example` 为 `config/bloggers.yaml`，按格式填入博主。
   - `handle`：小红书号（用户可见的号，可含字母）。
   - `user_id`：小红书主页 URL `/user/profile/<id>` 里的 24 位十六进制 ID（如 `6123689e000000000100930d`），不是小红书号、也不是纯数字。可用 `scripts/resolve_handles.py` 从浏览器解析。
   - `name`：推送时显示的名字。
   - `xsec_token`：从该博主笔记链接中取到的访问令牌。
2. 设置环境变量：

```bash
export FR_WEBHOOK_PLATFORM=wecom       # wecom | dingtalk | feishu
export FR_WEBHOOK_URL=https://...       # 机器人 webhook 地址
export FR_WEBHOOK_SECRET=SECxxx         # 仅钉钉加签需要
export FR_INTERVAL_SECONDS=3600         # 轮询间隔，默认 3600（60 分钟）
export FR_LOW_TIER_EVERY=3              # 低频博主每 3 轮扫一次（默认 3）
export FR_JITTER_RATIO=0.2              # 轮间隔随机抖动 ±20%（默认 0.2）
export FR_DB_PATH=data/state.sqlite3    # 状态库路径
export FR_MCP_ENDPOINT=http://localhost:18060/mcp
export FR_HIGHLIGHT_TRAVEL=2027-五一,2027-国庆   # 推送中突出指定出行时间，留空关闭
```

webhook 地址获取方式：在企业微信 / 钉钉 / 飞书的群设置里添加「自定义机器人」，复制它给的 webhook URL。钉钉若选择加签，把密钥填到 `FR_WEBHOOK_SECRET`。

`FR_HIGHLIGHT_TRAVEL` 可配置一个或多个出行时间（逗号分隔，格式 `YYYY-节日`，如 `2027-五一,2027-国庆`）。命中的笔记在推送中排到最前，标题前加「🔥节日」标记。留空即关闭，不影响看板和入库。

## 运行

```bash
.venv/bin/python -m fare_radar --check   # 只检查 MCP 登录状态
.venv/bin/python -m fare_radar --once    # 跑一轮，适合验证
.venv/bin/python -m fare_radar           # 常驻，按间隔轮询
```

`--config DIR` 可指定配置目录，默认 `config/`。

首次纳入监控的博主只建立基线，不推送历史笔记。状态存在 SQLite，重启后不会重复推送。webhook 发送失败时本轮不写库，下一轮重试。

常驻运行可用 nohup 或 systemd：

```bash
nohup .venv/bin/python -m fare_radar >> fare-radar.log 2>&1 &
```

## 未解析的博主

以下 2 个小红书号在浏览器搜索时没有精确匹配到用户主页，暂未纳入监控：

- `flightsfinder`
- `A131458888`

如需监控，请手动确认其主页 URL 中的 24 位十六进制 `user_id` 和 `xsec_token`，填入 `config/bloggers.yaml` 对应条目。

## 广告过滤

推送前用 LLM 判断笔记是否在推广某个 App，是广告则跳过推送，但仍照常入库、照常在看板显示。**默认关闭**，行为与以前完全一致。

启用需要在 `.env`（已被 gitignore）里配置三个变量：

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

## 数据看板

浏览器打开 `http://127.0.0.1:8090` 查看入库笔记。只监听本机，不对外暴露。

```bash
docker compose up -d web    # 启动看板（独立于采集服务）
```

支持按博主和发布时间筛选：博主下拉、自定义日期区间，以及「近 7 天 / 近 30 天 / 今年 / 全部」快捷按钮，两个维度可叠加。时间按笔记**发布时刻**计算（从 note_id 提取），不是入库时间。

还支持按路线筛选：出发地和目的地下拉（选项带命中条数），以及标题文本搜索框。出发地/目的地从标题里的地名用词表解析，包含城市和区域（江浙沪、大湾区、东南亚等）。因为标题是自由文本，只有约 31% 的笔记能同时识别出出发地和目的地——找不到的笔记可以用文本搜索兜底。文本搜索只搜标题，不搜正文。

所有筛选条件可叠加，列表按发布时间倒序，每 30 秒自动刷新，筛选条件不会被刷新打断。

星级判定：标题里没有出发地词、但有节假日时，会抓一次正文补出发地词参与判定，正文一并入库供看板使用。注意这只对文字正文有效，图片里的出发地读不到；历史笔记不回填正文。

出行时间筛选：从标题里解析「27年五一」「国庆」「正春节」这类出行假期，按 `年份 + 节日` 筛选。写了年份的直接用，没写年份的根据帖子发布时间推断（11 月发的「五一」算次年五一）。只覆盖元旦、春节、清明、五一、端午、中秋、国庆 7 个节日，卡片上会显示「出行 2027 五一」。出行时间是实时从标题解析的，不入库。

排序：默认按发布时间（最新在前）；「推荐排序」按时间与星级加权：`score = 星级 × 2 + max(0, 12 - 距今天数 × 0.8)`（今天 +12 分，每天减 0.8，15 天后归零）。近期高星优先，老帖之间按星级排。星级是运行时根据标题（和正文，如有）计算的。

看板上的「LLM 判断记录」折叠区展示每次广告判断的时间（北京）、笔记标题和结果（广告/普通/失败），每页 20 条可翻页。只记录启用广告过滤之后发生的调用。

看板只读数据库，不展示 `xsec_token`；笔记链接经后端重定向跳转，令牌不出现在页面源码里。

## token 失效

`xsec_token` 可能过期。服务会尝试用 `handle` 搜索并自动刷新；失败时通过 webhook 报警，需按博主笔记链接重新取 token 写入配置。登录态失效时同样会报警，需重新扫码。

## Docker 部署

```bash
docker compose up -d          # 启动 MCP 与 fare-radar
docker compose logs -f fare-radar
docker compose down           # 停止
```

MCP 登录态存在 `./docker-data/mcp/cookies.json`。若需重新登录，可用 agent-browser 导出 cookie 写入该文件（格式 `{"version":2,"seed":...,"cookies":[...]}`），或调用 MCP 工具 `get_login_qrcode` 扫码。

webhook 地址通过环境变量传入，未设置时只打日志不发送：

```bash
FR_WEBHOOK_URL=https://... docker compose up -d
```
