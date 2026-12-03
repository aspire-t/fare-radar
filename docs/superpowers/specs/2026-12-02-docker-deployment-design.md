# fare-radar Docker 部署设计（短设计）

日期：2026-12-02

## 意图

用户要求把「整个项目」在 Docker 里跑起来。整个项目 = fare-radar 服务 + 它依赖的 `xiaohongshu-mcp`。用户选了方案 A：两个容器 + compose 网络。

## 目标

- 一条 `docker compose up -d` 启动两个容器：MCP 与 fare-radar。
- MCP 用官方 `xpzouying/xiaohongshu-mcp:novnc` 镜像，提供 noVNC 供扫码登录，登录态挂 volume 持久。
- fare-radar 用自定义 Dockerfile，从源码构建，连同一 compose 网络内的 MCP。
- 无真实 webhook 地址时服务仍能启动，用「只打日志」的假 webhook 验证链路。

## 非目标

- 不做生产级编排（K8s、健康检查、自动扩缩容）。
- 不实现 webhook 地址管理 UI；地址用环境变量传入。
- 不改应用代码行为，除了允许 webhook 地址为空时降级为日志 notifier。

## 约束

- Docker 27.5.1 可用；compose 插件 v2.39.4 已装到 `~/.docker/cli-plugins/`。
- 宿主机 x86_64，磁盘充足。
- MCP 镜像 `xpzouying/xiaohongshu-mcp:novnc` 正在拉取，约 513MB。
- 真实 `config/bloggers.yaml` 含 19 个博主的 token，**不进 git**；docker 构建时不 COPY 它，运行时挂-host volume 只读传入。
- 用户尚未提供 webhook 地址。

## 方案

### 考虑过的方案

| 方案 | 做法 | 结论 |
|---|---|---|
| A. 两容器 + compose 网络 | 官方 MCP 镜像 + 自定义 fare-radar 镜像，同网络，volume 存登录态 | **用户选择** |
| B. 单容器 supervisord | 一个 Dockerfile 跑两个进程 | 弃用：登录/配置揉在一起，维护差 |
| C. 只容器化 fare-radar | MCP 留宿主机 | 弃用：MCP 当前没跑，且不符合「整个项目」 |

### 已定决策

- 用户选 A。
- 实现者决定（我）：webhook 地址为空时用日志 notifier 降级，让服务能启动验证链路；代价是通知不会真的发出，等用户给地址后填入环境变量即可切换。

## 设计

### 文件

```
fare-radar/
  Dockerfile              # 多阶段：python:3.12-slim，pip install -e .
  docker-compose.yml      # 两服务：mcp + fare-radar，共享网络
  .dockerignore           # 排除 .venv/.git/tests/data/.superpowers/config/bloggers.yaml
  docker-entrypoint.sh    # 等待 MCP 就绪后启动 fare-radar（可选）
  README.md               # 增加 Docker 部署小节
```

### compose 配置要点

```yaml
services:
  mcp:
    image: xpzouying/xiaohongshu-mcp:novnc
    container_name: xhs-mcp
    restart: unless-stopped
    volumes:
      - ./docker-data/mcp:/app/data
    ports:
      - "18060:18060"      # MCP HTTP
      - "6080:6080"        # noVNC 扫码
  fare-radar:
    build: .
    container_name: fare-radar
    restart: unless-stopped
    depends_on:
      - mcp
    environment:
      FR_MCP_ENDPOINT: http://mcp:18060/mcp
      FR_WEBHOOK_PLATFORM: ${FR_WEBHOOK_PLATFORM:-wecom}
      FR_WEBHOOK_URL: ${FR_WEBHOOK_URL:-}
      FR_INTERVAL_SECONDS: ${FR_INTERVAL_SECONDS:-1800}
    volumes:
      - ./config/bloggers.yaml:/app/config/bloggers.yaml:ro
      - ./docker-data/watch:/app/data
```

### 应用改动

`cli.py` 的 `post` 函数：当 `settings.webhook_url` 为空时，改为 `log.info("notification(noop): %s", payload)`，不发 HTTP。这样 `--check`、`--once`、常驻模式都能在没地址时跑起来。

`config.py` 的 `load_settings`：允许 `FR_WEBHOOK_URL` 为空（去掉 `ConfigError`）。

### 验证

1. `docker compose config` 校验配置语法。
2. `docker compose build` 构建 fare-radar 镜像。
3. `docker compose up -d` 启动两容器。
4. `docker compose ps` 确认两个都 Up。
5. `docker compose logs fare-radar` 看到启动日志、无 ConfigError。
6. 浏览器打开 `http://localhost:6080` 扫码登录 MCP（需用户操作）。
7. 登录后 `docker compose exec fare-radar python -m fare_radar --check` 确认登录态通。

## 交给实现者的部分

- Dockerfile 的具体基础镜像版本（python:3.12-slim 或 3.14-slim）。
- MCP 镜像内部 volume 路径需拉取后核实（`/app/data` 是推测）。
- noVNC 端口映射需核实（6080 是推测）。
- compose 服务名与网络别名。
