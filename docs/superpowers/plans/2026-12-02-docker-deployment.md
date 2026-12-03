# fare-radar Docker Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用 Docker Compose 一条命令启动 MCP 与 fare-radar 两个容器，让整个项目在 Docker 里跑起来。

**Architecture:** 官方 `xpzouying/xiaohongshu-mcp:novnc` 镜像跑 MCP，带 noVNC 供扫码；自定义 Python 镜像跑 fare-radar。两者在 compose 私有网络内通过服务名 `mcp` 通信。MCP 登录态与 SQLite 状态挂 volume 持久。webhook 地址为空时降级为日志 notifier，保证无地址也能启动。

**Tech Stack:** Docker 27.5.1、Docker Compose v2.39.4、Python 3.12-slim、`xpzouying/xiaohongshu-mcp:novnc`

**Spec:** `docs/superpowers/specs/2026-12-02-docker-deployment-design.md`

## Global Constraints

- 项目根目录 `/home/zhaoyu/Code/fare-radar`
- compose 插件已装在 `~/.docker/cli-plugins/docker-compose`，v2.39.4
- MCP 镜像 `xpzouying/xiaohongshu-mcp:novnc`，约 513MB
- 真实 `config/bloggers.yaml` 不进 git、不被 COPY 进镜像，运行时以只读 volume 挂载
- webhook 地址为空时降级为日志 notifier，不抛 `ConfigError`
- 宿主机 x86_64，磁盘充足

## Review Focus

- 无 webhook 地址时服务必须能启动：`FR_WEBHOOK_URL=''` 时 `load_settings` 不报错 → Task 1 测试 `test_empty_webhook_url_allowed`
- webhook 为空时通知只打日志不发 HTTP → Task 1 测试 `test_log_notifier_noop`
- compose 配置里真实 token 文件不被打进镜像 → Task 2 用 `.dockerignore` 排除并验证 build context
- 容器重启后登录态与状态不丢 → Task 3 验证 volume 挂载路径
- MCP 未就绪时 fare-radar 不能崩 → Task 3 验证常驻模式自带异常捕获

---

### Task 1: webhook 为空时降级为日志 notifier

**Files:**
- Modify: `src/fare_radar/config.py`
- Modify: `src/fare_radar/cli.py`
- Create: `tests/test_config.py`（追加）
- Create: `tests/test_cli.py`（追加）

**Interfaces:**
- Consumes: `Settings`、`load_settings`、`WebhookNotifier`
- Produces: `post(url, payload)` 在 url 为空时仅 log；`load_settings` 允许空 webhook URL

- [ ] **Step 1: 写失败测试**

```python
def test_empty_webhook_url_allowed(tmp_path):
    (tmp_path / "bloggers.yaml").write_text(
        "bloggers:\n  - handle: XIAOYANYA115\n    user_id: '6123689e000000000100930d'\n"
        "    name: A\n    xsec_token: tok\n"
    )
    env = {"FR_WEBHOOK_PLATFORM": "wecom", "FR_WEBHOOK_URL": ""}
    s = load_settings(tmp_path, env)
    assert s.webhook_url == ""
```

```python
def test_log_notifier_noop(caplog):
    from fare_radar.cli import make_post
    post = make_post("")
    with caplog.at_level("INFO"):
        post("", {"msgtype": "text"})
    assert "notification(noop)" in caplog.text
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv/bin/python -m pytest tests/test_config.py tests/test_cli.py -q`
Expected: FAIL（ConfigError / ImportError）

- [ ] **Step 3: 实现**

`config.py` 去掉 `if not url: raise ConfigError(...)`。`cli.py` 提取 `make_post(url: str) -> Callable[[str, dict], None]`：url 为空返回 lambda 只 `log.info("notification(noop): %s", payload)`；否则返回现有 httpx 实现。`main` 用 `post = make_post(settings.webhook_url)`。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/bin/python -m pytest tests/ -q`
Expected: PASS，原有 22 个 + 新增 2 个全绿

- [ ] **Step 5: 提交**

```bash
git add src/fare_radar/config.py src/fare_radar/cli.py tests/
git commit -m "feat: allow empty webhook url with log-only notifier"
```

---

### Task 2: Dockerfile 与构建上下文

**Files:**
- Create: `Dockerfile`
- Create: `.dockerignore`

**Interfaces:**
- Consumes: `pyproject.toml`、`src/`
- Produces: 可构建镜像 `fare-radar:local`

- [ ] **Step 1: 写 Dockerfile**

```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src/ src/
RUN pip install --no-cache-dir -e .
CMD ["python", "-m", "fare_radar"]
```

- [ ] **Step 2: 写 .dockerignore**

排除 `.git`、`.venv`、`tests/`、`data/`、`.superpowers/`、`config/bloggers.yaml`、`docs/`、`__pycache__`、`*.pyc`。

- [ ] **Step 3: 构建验证**

Run: `docker build -t fare-radar:local .`
Expected: 构建成功，镜像存在

- [ ] **Step 4: 验证真实 token 不在镜像里**

Run: `docker run --rm fare-radar:local sh -c 'ls /app/config 2>/dev/null || echo NO_CONFIG_DIR'`
Expected: 输出 `NO_CONFIG_DIR`（真实配置没进镜像）

- [ ] **Step 5: 提交**

```bash
git add Dockerfile .dockerignore
git commit -m "build: Dockerfile and dockerignore"
```

---

### Task 3: docker-compose.yml 与端到端启动

**Files:**
- Create: `docker-compose.yml`
- Modify: `README.md`

**Interfaces:**
- Consumes: `fare-radar:local` 镜像、官方 MCP 镜像
- Produces: `docker compose up -d` 一键启动

- [ ] **Step 1: 写 compose 配置**

按设计文档的 YAML 结构写 `docker-compose.yml`：两服务 `mcp`、`fare-radar`；mcp 用 `xpzouying/xiaohongshu-mcp:novnc`，映射 18060 与 6080，volume `./docker-data/mcp:/app/data`；fare-radar build 当前目录，environment 含 `FR_MCP_ENDPOINT=http://mcp:18060/mcp` 与 webhook 变量，volumes 挂 `./config/bloggers.yaml:/app/config/bloggers.yaml:ro` 和 `./docker-data/watch:/app/data`。

端口以镜像实际 ENTRYPOINT/EXPOSE 为准，构建后用 `docker inspect` 核实并调整。

- [ ] **Step 2: 校验配置语法**

Run: `docker compose config`
Expected: 输出解析后的完整配置，无报错

- [ ] **Step 3: 启动两个容器**

Run: `docker compose up -d`
Expected: 两容器创建并启动

- [ ] **Step 4: 验证容器状态与日志**

Run: `docker compose ps` 然后 `docker compose logs fare-radar | tail -20`
Expected: 两个服务 Up；fare-radar 日志无 ConfigError，显示开始轮询或等待登录

- [ ] **Step 5: 更新 README 并提交**

README 增加 Docker 部署小节：安装 compose（如需要）、`docker compose up -d`、打开 `http://localhost:6080` 扫码登录、`docker compose logs -f fare-radar` 查看。

```bash
git add docker-compose.yml README.md
git commit -m "deploy: docker compose for mcp and fare-radar"
```
