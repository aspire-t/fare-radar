from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Callable

from .config import Blogger, Settings
from .filter import has_region, match_scope
from .models import Note, published_at_from_note_id
from .notifier import build_cards
from .source import LoginExpiredError, NoteSource, TokenExpiredError
from .store import Store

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
    notifier.send("机票助手 登录失效", ["请重新扫码登录"])
    return RunResult(0, True)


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
    """标题里没有地区词时，抓一次正文补上，用于提升星级判定。"""
    enriched: list[Note] = []
    for note in notes:
        if has_region(note.title):
            enriched.append(note)
            continue
        try:
            desc = source.get_note_detail(note)
        except Exception as exc:
            log.warning("detail failed for %s: %s", note.note_id, exc)
            enriched.append(note)
            continue
        enriched.append(replace(note, context=desc))
    return enriched


def run_once(
    settings: Settings,
    source: NoteSource,
    store: Store,
    notifier,
    sleep: Callable[[float], None] = time.sleep,
) -> RunResult:
    try:
        if not source.check_login():
            return _login_alert(notifier)
    except LoginExpiredError:
        return _login_alert(notifier)

    new_notes: list[Note] = []
    pushable: list[Note] = []
    failed = 0
    for index, blogger in enumerate(settings.bloggers):
        if index > 0:
            sleep(3 + random.random() * 3)
        try:
            notes = fetch_with_retry(source, blogger, sleep=sleep)
        except LoginExpiredError:
            return _login_alert(notifier)
        except Exception as exc:
            log.warning("fetch failed for %s after retries: %s", blogger.handle, exc)
            failed += 1
            continue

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

    if failed == len(settings.bloggers) and settings.bloggers:
        notifier.send("机票助手 采集失败", [f"本轮 {failed} 个博主全部采集失败，请检查"])
        return RunResult(0, True)

    if not new_notes:
        return RunResult(0, False)

    names = {b.user_id: b.name for b in settings.bloggers}
    # 这些博主本身就是机票号，只要命中江浙沪/节假日范围就推送
    flight_notes = [note for note in pushable if match_scope(note.title)]
    flight_notes = _enrich_missing_region(flight_notes, source)

    if flight_notes:
        title = f"机票助手 发现 {len(flight_notes)} 条机票信息"
        try:
            for batch in build_cards(flight_notes):
                notifier.send_notes(title, batch, names)
        except Exception as exc:
            log.warning("notification failed: %s", exc)
            return RunResult(0, False)

    store.commit_notes(new_notes)
    return RunResult(len(flight_notes), False)
