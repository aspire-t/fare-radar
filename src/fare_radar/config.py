from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import yaml

log = logging.getLogger(__name__)


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Blogger:
    handle: str
    user_id: str
    name: str
    xsec_token: str


@dataclass(frozen=True)
class Settings:
    bloggers: list[Blogger]
    interval_seconds: int
    webhook_platform: str
    webhook_url: str
    webhook_secret: str | None
    db_path: Path
    quiet_start: int = 1
    quiet_end: int = 8
    timezone: str = "Asia/Shanghai"
    llm_endpoint: str = ""
    llm_model: str = "cn:glm-5.3-flash"
    llm_api_key: str | None = None
    low_tier_every: int = 3
    jitter_ratio: float = 0.2
    highlight_travel: tuple[str, ...] = ()
    quality_enabled: bool = False


def load_settings(config_dir: Path, env: Mapping[str, str]) -> Settings:
    config_file = config_dir / "bloggers.yaml"
    if not config_file.exists():
        raise ConfigError(f"missing config file: {config_file}")

    with config_file.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    entries = raw.get("bloggers") or []
    bloggers: list[Blogger] = []
    for i, item in enumerate(entries):
        if item.get("enabled", True) is False:
            continue
        handle = str(item.get("handle", "")).strip()
        user_id = str(item.get("user_id", "")).strip()
        name = str(item.get("name") or handle)
        xsec_token = str(item.get("xsec_token", "")).strip()
        if not handle:
            raise ConfigError(f"bloggers[{i}]: handle is required")
        if not user_id:
            log.warning("跳过未解析的博主: %s", handle)
            continue
        if len(user_id) != 24 or any(c not in "0123456789abcdef" for c in user_id.lower()):
            raise ConfigError(f"bloggers[{i}]: user_id must be a 24-char hex id (got {user_id!r})")
        bloggers.append(Blogger(handle, user_id, name, xsec_token))

    platform = env.get("FR_WEBHOOK_PLATFORM", "wecom")
    if platform not in {"wecom", "dingtalk", "feishu"}:
        raise ConfigError(f"unsupported webhook platform: {platform}")

    url = env.get("FR_WEBHOOK_URL", "").strip()

    interval_raw = env.get("FR_INTERVAL_SECONDS", "1800")
    try:
        interval = int(interval_raw)
    except ValueError:
        raise ConfigError(f"FR_INTERVAL_SECONDS must be an integer (got {interval_raw!r})") from None
    if interval <= 0:
        raise ConfigError("FR_INTERVAL_SECONDS must be positive")

    def _hour(name: str, default: int) -> int:
        raw = env.get(name, str(default)).strip()
        try:
            value = int(raw)
        except ValueError:
            raise ConfigError(f"{name} must be an integer (got {raw!r})") from None
        if not 0 <= value <= 23:
            raise ConfigError(f"{name} must be 0-23 (got {value})")
        return value

    def _positive_int(name: str, default: int) -> int:
        raw = env.get(name, str(default)).strip()
        try:
            value = int(raw)
        except ValueError:
            raise ConfigError(f"{name} must be an integer (got {raw!r})") from None
        if value < 1:
            raise ConfigError(f"{name} must be >= 1 (got {value})")
        return value

    def _ratio(name: str, default: float) -> float:
        raw = env.get(name, str(default)).strip()
        try:
            value = float(raw)
        except ValueError:
            raise ConfigError(f"{name} must be a number (got {raw!r})") from None
        if not 0 <= value < 1:
            raise ConfigError(f"{name} must be 0-1 (got {value})")
        return value

    return Settings(
        bloggers=bloggers,
        interval_seconds=interval,
        webhook_platform=platform,
        webhook_url=url,
        webhook_secret=env.get("FR_WEBHOOK_SECRET") or None,
        db_path=Path(env.get("FR_DB_PATH", "data/state.sqlite3")),
        quiet_start=_hour("FR_QUIET_START", 1),
        quiet_end=_hour("FR_QUIET_END", 8),
        timezone=env.get("FR_TIMEZONE", "Asia/Shanghai"),
        llm_endpoint=env.get("FR_LLM_ENDPOINT", "").strip(),
        llm_model=env.get("FR_LLM_MODEL", "cn:glm-5.3-flash").strip(),
        llm_api_key=env.get("FR_LLM_API_KEY") or None,
        low_tier_every=_positive_int("FR_LOW_TIER_EVERY", 3),
        jitter_ratio=_ratio("FR_JITTER_RATIO", 0.2),
        highlight_travel=tuple(
            item.strip()
            for item in env.get("FR_HIGHLIGHT_TRAVEL", "").split(",")
            if item.strip()
        ),
        quality_enabled=env.get("FR_QUALITY_ENABLED", "1").strip().lower()
        not in {"0", "false", "no", "off"},
    )
