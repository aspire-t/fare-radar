from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Callable

import httpx

from .ad_filter import is_ad
from .config import Blogger, Settings
from .filter import HOLIDAY_KEYWORDS, has_region, match_scope
from .models import TZ, Note, published_at_from_note_id
from .notifier import build_cards
from .pacing import Pacing, assign_tiers, should_skip
from .quality import score_new_notes
from .source import (
    LoginExpiredError,
    McpTimeoutError,
    McpUnavailableError,
    NoteSource,
    TokenExpiredError,
)
from .store import Store
from .travel_date import highlighted_label

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunResult:
    new_count: int
    alerted: bool


def in_quiet_window(now: datetime, start: int, end: int) -> bool:
    """静默时段内不轮询。start==end 表示不启用。支持跨零点。"""
    if start == end:
        return False
    hour = now.hour
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end


def seconds_until_active(now: datetime, start: int, end: int) -> float:
    """距离静默时段结束还需等待的秒数。"""
    if not in_quiet_window(now, start, end):
        return 0.0
    resume = now.replace(hour=end, minute=0, second=0, microsecond=0)
    if resume <= now:
        resume += timedelta(days=1)
    return (resume - now).total_seconds()


def _login_alert(notifier) -> RunResult:
    """登录失效只在状态从正常变失效时告警一次，避免 MCP 抖动期间反复打扰。"""
    if getattr(notifier, "_login_alerted", False):
        return RunResult(0, True)
    notifier._login_alerted = True
    notifier.send("机票助手 登录失效", ["请重新扫码登录"])
    return RunResult(0, True)


def _token_alert(notifier, blogger: Blogger) -> None:
    """token 失效按博主去重告警，避免每轮刷屏。"""
    key = "_token_alerted"
    alerts = getattr(notifier, key, None)
    if alerts is None:
        alerts = set()
        setattr(notifier, key, alerts)
    if blogger.user_id in alerts:
        return
    alerts.add(blogger.user_id)
    notifier.send(
        "机票助手 token 失效",
        [f"{blogger.name}（{blogger.handle}）的 xsec_token 已失效，请更新后重启"],
    )


def _list_with_token_retry(source: NoteSource, blogger: Blogger) -> list[Note]:
    try:
        return source.list_notes(blogger)
    except TokenExpiredError:
        fresh = source.refresh_token(blogger)
        if not fresh:
            log.warning("token refresh failed for %s", blogger.handle)
            return []
        try:
            return source.list_notes(replace(blogger, xsec_token=fresh))
        except LoginExpiredError:
            raise
        except TokenExpiredError as exc:
            log.warning("retry failed for %s: %s", blogger.handle, exc)
            return []


RETRY_ATTEMPTS = 3  # 首次 + 2 次重试
RETRY_DELAY_SECONDS = 3.0


def fetch_with_retry(
    source: NoteSource,
    blogger: Blogger,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = RETRY_ATTEMPTS,
) -> list[Note]:
    """拉取单个博主笔记，普通异常最多重试 2 次；登录失效不重试。"""
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            return _list_with_token_retry(source, blogger)
        except LoginExpiredError:
            raise
        except Exception as exc:
            last_exc = exc
            if attempt < attempts - 1:
                log.warning(
                    "fetch failed for %s (attempt %d/%d): %s",
                    blogger.handle,
                    attempt + 1,
                    attempts,
                    exc,
                )
                sleep(RETRY_DELAY_SECONDS)
    assert last_exc is not None
    raise last_exc


def _enrich_missing_region(notes: list[Note], source: NoteSource) -> list[Note]:
    """标题有节假日但无地区词时，抓一次正文补上，用于提升星级判定。"""
    enriched: list[Note] = []
    for note in notes:
        if has_region(note.title) or not any(k in note.title for k in HOLIDAY_KEYWORDS):
            enriched.append(note)
            continue
        try:
            desc = source.get_note_detail(note)
        except Exception as exc:
            log.warning("detail failed for %s: %s", note.note_id, exc)
            enriched.append(note)
            continue
        clean = re.sub(r"#[^\s#]+#?", "", desc)
        enriched.append(replace(note, context=clean))
    return enriched


def _filter_ads(
    flight_notes: list[Note],
    source: NoteSource,
    settings: Settings,
    enriched: list[Note],
    client,
    store=None,
) -> tuple[list[Note], list[Note]]:
    """补抓缺失正文并过滤广告；任何失败都保留原笔记（不误杀）。"""
    checked: list[Note] = []
    for note in flight_notes:
        current = note
        if not current.context:
            try:
                desc = source.get_note_detail(current)
                clean = re.sub(r"#[^\s#]+#?", "", desc)
                current = replace(current, context=clean)
                enriched = [
                    current if item.note_id == current.note_id else item
                    for item in enriched
                ]
            except Exception as exc:
                log.warning("ad detail failed for %s: %s", note.note_id, exc)
        if current.context and is_ad(current, settings, client, store):
            continue
        checked.append(current)
    return checked, enriched


def _mcp_failure_alert(notifier, pacing: Pacing | None, message: str) -> RunResult:
    if pacing is not None:
        pacing.backoff.record_global_failure()
    if not getattr(notifier, "_mcp_unavailable_alerted", False):
        notifier._mcp_unavailable_alerted = True
        notifier.send("机票助手 采集失败", [message])
    return RunResult(0, True)


def run_once(
    settings: Settings,
    source: NoteSource,
    store: Store,
    notifier,
    sleep: Callable[[float], None] = time.sleep,
    llm_client=None,
    pacing: Pacing | None = None,
) -> RunResult:
    logged_in = False
    for attempt in range(2):
        try:
            logged_in = source.check_login()
            break
        except McpTimeoutError as exc:
            if attempt == 0:
                log.warning("MCP login check timed out, retrying once: %s", exc)
                sleep(RETRY_DELAY_SECONDS)
                continue
            # 预检超时只说明 MCP 当前较慢；继续采集，由每个博主的调用验证登录态
            log.warning("MCP login check timed out after retry, continuing collection: %s", exc)
            logged_in = True
            break
        except McpUnavailableError as exc:
            # MCP 网络异常：按失败轮处理，触发全局退避，但不误报登录失效
            log.warning("MCP unavailable during login check: %s", exc)
            return _mcp_failure_alert(notifier, pacing, "MCP 服务不可达，请检查")
        except LoginExpiredError:
            return _login_alert(notifier)
    if not logged_in:
        return _login_alert(notifier)
    notifier._login_alerted = False
    notifier._mcp_unavailable_alerted = False

    try:
        store.prune_llm_calls(keep_days=90)
    except Exception as exc:
        log.warning("llm call prune failed: %s", exc)

    new_notes: list[Note] = []
    pushable: list[Note] = []
    failed = 0
    scanned = 0
    consecutive_mcp_failures = 0

    if pacing is not None:
        now = datetime.now(TZ)
        stale = (
            pacing.tiers_updated_at is not None
            and (now - pacing.tiers_updated_at) >= timedelta(hours=24)
        )
        if not pacing.tiers or stale:
            pacing.tiers = assign_tiers(
                store, [b.user_id for b in settings.bloggers], now
            )
            pacing.tiers_updated_at = now
    if pacing is not None:
        pacing.skipped.clear()

    for index, blogger in enumerate(settings.bloggers):
        cooling_until = None
        if pacing is not None:
            cooling_until = pacing.backoff.skip_until(blogger.user_id, datetime.now(TZ))
        if pacing is not None and (
            cooling_until is not None
            or should_skip(
                blogger.user_id,
                pacing.tiers.get(blogger.user_id, "high"),
                pacing.round_index,
                settings.low_tier_every,
            )
        ):
            pacing.skipped.add(blogger.user_id)
            if cooling_until is not None:
                log.info("博主 %s 失败退避中，跳过至 %s", blogger.handle, cooling_until)
            continue
        if index > 0:
            sleep(3 + random.random() * 3)
        scanned += 1
        try:
            if pacing is not None:
                # pacing 模式：单次拉取，不重试、不刷新 token
                notes = source.list_notes(blogger)
                pacing.backoff.record_success(blogger.user_id)
            else:
                notes = fetch_with_retry(source, blogger, sleep=sleep)
        except TokenExpiredError:
            # token 失效不计失败、不退避（否则该博主永久冷却），只告警一次
            consecutive_mcp_failures = 0
            _token_alert(notifier, blogger)
            continue
        except LoginExpiredError:
            return _login_alert(notifier)
        except Exception as exc:
            log.warning("fetch failed for %s: %s", blogger.handle, exc)
            failed += 1
            if isinstance(exc, McpUnavailableError):
                consecutive_mcp_failures += 1
            else:
                consecutive_mcp_failures = 0
            if pacing is not None:
                pacing.backoff.record_failure(blogger.user_id)
            if consecutive_mcp_failures >= 2:
                log.warning(
                    "MCP 连续失败 %d 次，提前结束本轮采集", consecutive_mcp_failures
                )
                break
            continue

        consecutive_mcp_failures = 0
        if not store.is_known_blogger(blogger.user_id):
            store.mark_blogger_seen(blogger.user_id, notes)
            continue

        watermark = store.latest_published_at(blogger.user_id)
        fresh = store.find_new_notes(blogger.user_id, notes)
        for note in fresh:
            published = published_at_from_note_id(note.note_id)
            if watermark is not None and published is not None and published <= watermark:
                continue
            pushable.append(note)
        new_notes.extend(fresh)

    if pacing is not None:
        if scanned > 0 and failed == scanned:
            pacing.backoff.record_global_failure()
        else:
            pacing.backoff.record_global_success()

    all_failed = (
        (scanned > 0 and failed == scanned)
        if pacing is not None
        else (failed == len(settings.bloggers) and bool(settings.bloggers))
    )
    if all_failed:
        notifier.send("机票助手 采集失败", [f"本轮 {failed} 个博主全部采集失败，请检查"])
        return RunResult(0, True)

    if not new_notes:
        return RunResult(0, False)

    # 对全部新入库笔记抓正文，让 context 一并入库；推送子集从 enrich 结果里取
    enriched = _enrich_missing_region(new_notes, source)

    names = {b.user_id: b.name for b in settings.bloggers}
    pushable_ids = {note.note_id for note in pushable}
    flight_notes = [
        note for note in enriched
        if note.note_id in pushable_ids and match_scope(note.title)
    ]

    if settings.highlight_travel:
        flight_notes.sort(
            key=lambda n: highlighted_label(
                n.title, published_at_from_note_id(n.note_id),
                settings.highlight_travel,
            ) is None
        )

    if settings.llm_endpoint and flight_notes:
        owned_client = None
        client = llm_client
        if client is None:
            client = owned_client = httpx.Client()
        try:
            flight_notes, enriched = _filter_ads(
                flight_notes, source, settings, enriched, client, store)
        finally:
            if owned_client is not None:
                owned_client.close()

    if flight_notes:
        batches = list(build_cards(flight_notes))
        try:
            for index, batch in enumerate(batches, 1):
                suffix = f"（第 {index}/{len(batches)} 批）" if len(batches) > 1 else ""
                title = f"机票助手 发现 {len(batch)} 条机票信息{suffix}"
                notifier.send_notes(title, batch, names)
        except Exception as exc:
            log.warning("notification failed: %s", exc)
            return RunResult(0, False)

    store.commit_notes(enriched)
    if settings.quality_enabled and settings.llm_endpoint:
        try:
            score_new_notes(enriched, source, settings, store, client=llm_client)
        except Exception as exc:
            log.warning("quality scoring failed: %s", exc)
    return RunResult(len(flight_notes), False)
