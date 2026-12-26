from __future__ import annotations

import argparse
import logging
import os
import random
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import ConfigError, load_settings
from .notifier import WebhookNotifier
from .pacing import Pacing
from .source import McpNoteSource, make_mcp_caller
from .store import Store
from .watcher import in_quiet_window, run_once, seconds_until_active

log = logging.getLogger(__name__)


def _load_dotenv(path: Path) -> None:
    """把 .env 里的 FR_* 变量补进环境（不覆盖已有值），无需额外依赖。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key.startswith("FR_") and key not in os.environ:
            os.environ[key] = value


_load_dotenv(Path(__file__).resolve().parents[2] / ".env")

MCP_ENDPOINT = os.getenv("FR_MCP_ENDPOINT", "http://localhost:18060/mcp")


def make_post(url: str):
    if not url:
        return lambda _url, payload: log.info("notification(noop): %s", payload)

    def post(_url: str, payload: dict) -> None:
        import httpx

        response = httpx.post(_url, json=payload, timeout=15)
        response.raise_for_status()

    return post


def compute_sleep(base: float, jitter_ratio: float, pause: float, rng=None) -> float:
    """基础间隔 + 随机抖动 + 退避增量，下限 60 秒。"""
    if rng is None:
        rng = random
    return max(
        60.0,
        base * (1 + rng.uniform(-jitter_ratio, jitter_ratio)) + pause,
    )


def quiet_wait(settings, sleep=time.sleep, now_fn=None) -> bool:
    """静默时段内睡到恢复时刻并返回 True；否则返回 False。"""
    tz = ZoneInfo(settings.timezone)
    now = (now_fn or (lambda: datetime.now(tz)))()
    if not in_quiet_window(now, settings.quiet_start, settings.quiet_end):
        return False
    wait = seconds_until_active(now, settings.quiet_start, settings.quiet_end)
    log.info(
        "静默时段（%02d:00-%02d:00），暂停轮询，%.0f 秒后恢复",
        settings.quiet_start,
        settings.quiet_end,
        wait,
    )
    sleep(wait)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fare-radar")
    parser.add_argument("--once", action="store_true", help="run a single poll round")
    parser.add_argument("--check", action="store_true", help="check MCP login status only")
    parser.add_argument(
        "--score-backfill",
        action="store_true",
        help="fetch missing note bodies and score post quality for existing notes",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=90,
        help="backfill window in days for --score-backfill (default: 90, 0 = all)",
    )
    parser.add_argument("--config", default="config", help="config directory (default: config)")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    try:
        settings = load_settings(Path(args.config), os.environ)
    except ConfigError as exc:
        log.error("config error: %s", exc)
        return 2

    caller = make_mcp_caller(MCP_ENDPOINT)
    source = McpNoteSource(caller)
    store = Store(settings.db_path)
    store.initialize()

    post = make_post(settings.webhook_url)

    notifier = WebhookNotifier(
        settings.webhook_platform, settings.webhook_url, settings.webhook_secret, post,
        highlight_travel=settings.highlight_travel,
    )

    if args.check:
        try:
            ok = source.check_login()
        except Exception as exc:
            print(f"login check failed: {exc}")
            return 1
        print("login ok" if ok else "login expired — please scan QR code again")
        return 0 if ok else 1

    if args.score_backfill:
        from .quality import backfill_quality

        if not settings.llm_endpoint:
            print("FR_LLM_ENDPOINT is not configured")
            return 2
        try:
            ok = source.check_login()
        except Exception as exc:
            print(f"login check failed: {exc}")
            return 1
        if not ok:
            print("login expired — please scan QR code again")
            return 1
        result = backfill_quality(settings, source, store, days=args.days)
        if result.get("error"):
            print(result["error"])
            return 2
        log.info(
            "quality backfill done: %d scored, %d failed, %d skipped",
            result["scored"],
            result["failed"],
            result["skipped"],
        )
        return 0

    if args.once:
        result = run_once(settings, source, store, notifier)
        log.info("round done: %d new notes, alerted=%s", result.new_count, result.alerted)
        return 0

    pacing = Pacing(tiers={})
    while True:
        if quiet_wait(settings):
            # 静默结束后立刻跑一轮，把夜间积累的新帖一次性推出去
            pass
        try:
            result = run_once(settings, source, store, notifier, pacing=pacing)
            log.info("round done: %d new notes, alerted=%s", result.new_count, result.alerted)
        except Exception as exc:
            log.exception("round failed: %s", exc)
        pacing.round_index += 1
        pause = pacing.backoff.global_pause(settings.interval_seconds)
        wait = compute_sleep(settings.interval_seconds, settings.jitter_ratio, pause)
        log.info("next round in %.0f seconds (base=%.0f, backoff=%.0f)",
                 wait, settings.interval_seconds, pause)
        time.sleep(wait)


if __name__ == "__main__":
    sys.exit(main())
