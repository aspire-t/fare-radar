# fare-radar 数据看板设计

日期：2026-12-03

## 目标

做一个本机网页，查看 SQLite 里入库的笔记，支持**按博主**和**按发布时间**两个维度筛选。

## 已确认的决定

- 访问范围：仅本机 `127.0.0.1:8090`，不暴露到外网，不加登录认证。
- 时间维度：**发布时间**（笔记实际发布时刻），不是入库时间 `first_seen_at`。
- 第一版范围：列表 + 筛选，不做统计图表。
- 页面每 30 秒自动刷新一次。

以下是我做的决定，不是用户明确要求的：

- 架构用独立 Web 容器，复用现有镜像，只读挂载数据库（理由见下）。
- 前端用原生 HTML/CSS/JS 单页，无构建步骤、无前端框架。
- 笔记链接走后端 `/go/{note_id}` 重定向，避免 `xsec_token` 明文出现在页面源码里。

## 现状事实（决定了设计）

- 数据库在容器内 `/app/data/state.sqlite3`，宿主机对应 `docker-data/watch/state.sqlite3`；根目录 `data/state.sqlite3` 是空的旧文件，不要用。
- 21 个博主，1322 条笔记，且持续增长。
- `notes` 表字段：`note_id / blogger_user_id / title / xsec_token / first_seen_at`。
- `bloggers` 表只有 `user_id`，**没有昵称**；昵称在只读挂载的 `config/bloggers.yaml` 里。
- **发布时间藏在 `note_id` 前 8 位**（十六进制 Unix 时间戳）。已实测：`609a42f4…` → 2021-05-11，`6b1145a2…` → 2026-12-03，转换可靠，**不需要改表**。
- 发布时间与入库时间差异极大：有条笔记发布于 2025-05-10，入库是 2026-12-02。所以时间筛选必须用发布时间。
- 星级由 `filter.star_level(title) -> int` 运行时计算，未入库。
- `xsec_token` 是笔记访问凭证，不能出现在页面 HTML/JSON 中。

## 架构

在 `docker-compose.yml` 增加一个 `web` 服务，复用 `fare-radar:local` 镜像，用不同命令启动 `fare_radar.web`：

```yaml
  web:
    image: fare-radar:local
    container_name: fare-radar-web
    restart: unless-stopped
    command: ["python", "-m", "fare_radar.web"]
    volumes:
      - ./docker-data/watch:/app/data:ro
      - ./config/bloggers.yaml:/app/config/bloggers.yaml:ro
    ports:
      - "127.0.0.1:8090:8090"
```

依赖加 `fastapi>=0.110`、`uvicorn>=0.27` 到 `pyproject.toml`。

**为什么独立容器而不是塞进现有容器**：Web 只读数据库，轮询进程读写数据库。拆开后 Web 可以单独重启、升级，不影响采集；端口绑定 `127.0.0.1` 保证只有本机能访问。

SQLite 读写并发：连接设 `busy_timeout=5000`。30 分钟轮询、单进程写入，冲突概率极低。

## 数据层

新增 `src/fare_radar/web_data.py`，负责把库里的行转成页面要的数据：

1. **发布时间提取**：`datetime.fromtimestamp(int(note_id[:8], 16), tz=ZoneInfo("Asia/Shanghai"))`。前 8 位非法或超出合理范围（2000-01-01 ~ 现在+1天）时返回 `None`，这类笔记在时间筛选时排除，在「全部」时归入「时间未知」。
2. **博主昵称**：从 `config/bloggers.yaml` 读 `user_id -> name`。读不到的降级显示 `user_id` 前 8 位。
3. **星级**：复用 `filter.star_level(title)`。
4. **不返回 `xsec_token`**。返回的笔记对象字段：`note_id / title / blogger_name / published_at / star_level / url`。

## API

| 端点 | 说明 |
|---|---|
| `GET /` | 返回单页 HTML |
| `GET /api/bloggers` | `[{user_id, name, note_count}]`，按笔记数倒序 |
| `GET /api/notes?blogger_id=&start=&end=&limit=&offset=` | 筛选后的笔记列表 + 总数 |
| `GET /go/{note_id}` | 查 `xsec_token`，302 跳转到小红书笔记页 |

筛选参数：

- `blogger_id`：可选，24 位字符串；空表示全部博主。
- `start` / `end`：可选，`YYYY-MM-DD`，按北京时间自然日，**含两端**。只给 `start` 表示「之后」，只给 `end` 表示「之前」。
- `limit` 默认 50，最大 200；`offset` 默认 0。
- 排序：`published_at` 倒序（最新发布在前），时间未知的排最后。

响应形如 `{"total": 47, "notes": [...]}`。

## 页面

单页，三块：

1. **顶部概览**：博主数、笔记总数、当前筛选结果数。（不做图表。）
2. **筛选栏**：博主下拉（显示昵称，含「全部」）+ 开始日期 + 结束日期 + 快捷按钮（近 7 天 / 近 30 天 / 今年 / 全部）+ 「应用」按钮。
3. **笔记列表**：每条显示星级（5 星标）、标题、博主昵称、发布时间（YYYY-MM-DD HH:MM）、「查看笔记 →」链接。分页或「加载更多」。

交互细节：

- 刷新时保留当前筛选条件和滚动位置，不打断用户。
- 自动刷新每 30 秒，页面不可见时暂停（`document.visibilityState`）。
- 结果为空时显示明确提示，不是空白页。
- `xsec_token` 不出现在 HTML、JSON、DOM 里；「查看笔记」指向 `/go/{note_id}`，由后端拼 token 后 302。

视觉上保持简洁：浅色背景、卡片式列表、星级用符号而非图片，手机上也能读。

## 明确不做

- 不做图表 / 统计面板（留到用一阵子之后再评估）。
- 不做登录认证（仅绑本机）。
- 不做笔记正文展示（库里没有，抓正文会显著增加风控风险）。
- 不做编辑 / 删除笔记功能（看板只读）。
- 不改现有 `notes` 表结构。

## 验证

- 单测：note_id → 发布时间转换（正常值、非法值、边界值）；筛选逻辑（博主 + 时间叠加、只有 start、只有 end、含端点）；`xsec_token` 不出现在 API 响应中。
- 集成：容器起来后用 `curl` 打 `/api/bloggers`、`/api/notes`，核对总数与库里一致；用浏览器确认页面筛选可用、`/go/{note_id}` 能跳到小红书。
- 安全：确认 `curl http://127.0.0.1:8090` 能通，从另一台机器访问不通。

## 待用户确认

无。所有关键决策已确认或按合理默认定好。
